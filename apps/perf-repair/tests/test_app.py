import json
import logging
import shutil
import os
from pathlib import Path

import pytest

from perfrepair.app.__main__ import main
from perfrepair.app.find.constants import Constants
from perfrepair.app.facts.dependencies import bundled, read_libraries, registrations
from perfrepair.app.facts.versions import pinned_versions
from perfrepair.app.detect import detect
from cryptobench.shared.errors.failures import GateError
from perfrepair.app.facts.gate import open_app, open_apps
from perfrepair.app.find.imports import import_reason
from perfrepair.config.load import load
from perfrepair.config.stops import install_stops
from perfrepair.app.resolve import resolve
from perfrepair.app.facts.roots import project_roots
from perfrepair.app.find.scan import call_pattern, scan
from perfrepair.app.facts.sdk import sdk_levels
from perfrepair.app.find.sources import GENERATED, MAIN, TEST, build_files, copy_dirs, origin, skipped_copies, source_files
from perfrepair.data_handler.inbound import RunContext
from perfrepair.dto import ProviderEntry
from perfrepair.source.language import JAVA, KOTLIN
from perfrepair.source.code import Code
from perfrepair.source.lexer import literal
from perfrepair.app.facts.path_id import path_id
from helpers import with_results

F = Path(__file__).parent / "fixtures"
APP = F / "app"
MANIFEST = F / "results" / "test-api36-00000000" / "manifest.yaml"


@pytest.fixture
def run():
    context = RunContext.load(MANIFEST)
    return context.manifest, context.probe, context.names


def _android(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "settings.gradle").write_text("")
    (root / "src" / "main" / "java").mkdir(parents=True)
    return root


def _sites(text: str, probe, language=JAVA):
    return scan(Code.of(text, language), "A", MAIN, call_pattern(probe.index.engine_types))


def test_gate_accepts_an_android_project():
    app = open_app(APP)
    assert app.path == APP.resolve() and app.files > 0


@pytest.mark.parametrize("make, reason", [
    (lambda r: r / "missing", "not_a_directory"),
    (lambda r: r, "not_android_project"),
])
def test_gate_refuses_with_a_coded_reason(tmp_path, make, reason):
    with pytest.raises(GateError) as e:
        open_app(make(tmp_path))
    assert e.value.reason == reason


def test_gate_needs_a_manifest_or_a_source_set(tmp_path):
    (tmp_path / "build.gradle").write_text("")
    with pytest.raises(GateError, match="not_android_project"):
        open_app(tmp_path)
    (tmp_path / "AndroidManifest.xml").write_text("<manifest/>")
    assert open_app(tmp_path).files == 2


def test_gate_refuses_a_symlink_out_of_the_root(tmp_path):
    root = _android(tmp_path / "app")
    os.symlink(tmp_path, root / "src" / "main" / "java" / "out")
    with pytest.raises(GateError) as e:
        open_app(root)
    assert e.value.reason == "escapes_root"


def test_roots_top_level_is_the_folder_itself(tmp_path):
    _android(tmp_path / "app")
    (tmp_path / "app" / "lib").mkdir()
    (tmp_path / "app" / "lib" / "settings.gradle").write_text("")
    assert project_roots(tmp_path / "app") == ["."]
    (tmp_path / "bare" / "mod").mkdir(parents=True)
    (tmp_path / "bare" / "build.gradle").write_text("")
    _android(tmp_path / "bare" / "mod")
    assert project_roots(tmp_path / "bare") == ["."]


def test_roots_nested_and_several(tmp_path):
    _android(tmp_path / "one")
    (tmp_path / "deep" / "two" / "src" / "main" / "kotlin").mkdir(parents=True)
    (tmp_path / "deep" / "two" / "build.gradle.kts").write_text("")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "build.gradle").write_text("")
    _android(tmp_path / "build" / "skipped")
    assert project_roots(tmp_path) == ["deep/two", "one"]
    assert [a.projectRoot for a in open_apps(tmp_path)] == ["deep/two", "one"]


def test_roots_stop_at_the_depth_bound(tmp_path):
    _android(tmp_path / "a" / "b" / "c" / "d" / "e")
    assert project_roots(tmp_path) == []
    assert project_roots(tmp_path / "a") == ["b/c/d/e"]


def test_no_root_is_not_an_android_project(tmp_path):
    (tmp_path / "web" / "src").mkdir(parents=True)
    (tmp_path / "web" / "package.json").write_text("{}")
    with pytest.raises(GateError) as e:
        open_apps(tmp_path)
    assert e.value.reason == "not_android_project"


def test_roots_never_follow_a_symlink_out_of_the_folder(tmp_path):
    _android(tmp_path / "outside")
    (tmp_path / "app").mkdir()
    os.symlink(tmp_path / "outside", tmp_path / "app" / "android")
    with pytest.raises(GateError) as e:
        open_apps(tmp_path / "app")
    assert e.value.reason == "escapes_root"


def test_command_writes_one_unit_per_root(tmp_path):
    src = tmp_path / "src"
    for rel in ("android", "android_donation"):
        _android(src / rel)
        (src / rel / "src" / "main" / "java" / "A.java").write_text(
            "import javax.crypto.Cipher;\nclass A { void f() { Cipher.getInstance(\"AES\"); } }\n")
    assert main(["--app", str(src), "--device-results", str(with_results(tmp_path / "run"))]) == 0
    for rel in ("android", "android_donation"):
        unit = f"{path_id(src)}.{rel}"
        out = tmp_path / "run" / unit
        assert json.loads((out / "app.json").read_text())["projectRoot"] == rel
        assert json.loads((out / "scopes.json").read_text())["app"] == unit


def test_gate_caps_size(tmp_path):
    root = _android(tmp_path)
    (root / "src" / "main" / "java" / "A.java").write_text("x" * 100)
    with pytest.raises(GateError) as e:
        open_app(root, max_source_bytes=50)
    assert e.value.reason == "too_large"


def test_a_copy_folder_apps_copies_names_is_not_scanned_and_is_counted(tmp_path):
    app = tmp_path / "app"
    for rel in ("src/main/java/A.java", "NONE_TRANSFORMED_/src/main/java/A.java", "lib/NONE_TRANSFORMED_/B.java"):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text("class A {}")
    assert len(source_files(app)) == 3 and skipped_copies(app) == 0
    (tmp_path / "perfrepair.yaml").write_text("apps: {copies: [NONE_TRANSFORMED_]}\n")
    install_stops(load(tmp_path / "perfrepair.yaml", {}, {}))
    assert [f.rel for f in source_files(app)] == ["src/main/java/A.java"]
    assert skipped_copies(app) == 2


def test_a_bad_apps_copies_value_warns_and_skips_no_folder(tmp_path, caplog):
    (tmp_path / "NONE_TRANSFORMED_").mkdir()
    (tmp_path / "perfrepair.yaml").write_text("apps: {copies: NONE_TRANSFORMED_}\n")
    install_stops(load(tmp_path / "perfrepair.yaml", {}, {}))
    with caplog.at_level(logging.WARNING):
        assert copy_dirs() == frozenset() and skipped_copies(tmp_path) == 0
    assert any("apps.copies" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


def test_sources_are_tagged_and_ignored_folders_skipped():
    tags = {f.rel: f.origin for f in source_files(APP)}
    assert tags["src/test/java/demo/CryptoTest.java"] == TEST
    assert tags["src/main/kotlin/demo/Vault.kt"] == MAIN
    assert not any(r.startswith("build/") for r in tags)
    assert origin(Path("app/src/androidTest/java/A.kt")) == TEST
    assert origin(Path("app/src/sharedTest/java/A.kt")) == TEST
    assert origin(Path("app/src/generated/java/A.java")) == GENERATED


def test_lexer_masks_comments_strings_and_nested_kotlin_comments():
    code = Code.of('/* a /* b */ c */ val s = "x}" // d\n', KOTLIN)
    assert code.masked.strip().startswith("val s =") and "}" not in code.masked
    assert literal('"AES/$m"', KOTLIN) is None and literal('"AES/$m"', JAVA) == "AES/$m"
    assert literal('"""raw"""', KOTLIN) == "raw"


def test_calls_inside_comments_and_strings_are_not_sites(run):
    sites = _sites('class A {\n'
                   '  // Object a = Cipher.getInstance("AES/GCM/NoPadding");\n'
                   '  /* Object b = Mac.getInstance("HmacSHA256"); */\n'
                   '  String s = "Mac.getInstance(x)"; Object c = Mac.getInstance("HmacSHA256");\n'
                   '}\n', run[1])
    assert [(s.engineType, s.line) for s in sites] == [("Mac", 4)]


def test_a_call_split_across_lines_keeps_its_exact_text(run):
    [site] = _sites('val c = Cipher\n    .getInstance(\n  "AES/GCM/NoPadding",\n "Fast")\n', run[1], KOTLIN)
    assert site.line == 1 and site.algorithm.literal == "AES/GCM/NoPadding" and site.provider.literal == "Fast"
    assert site.call == 'Cipher\n    .getInstance(\n  "AES/GCM/NoPadding",\n "Fast")'


@pytest.mark.parametrize("text, reason", [
    ("import javax.crypto.Cipher;\n", None),
    ("import javax.crypto.*;\n", None),
    ("import com.other.Cipher;\n", "other_import"),
    ("import javax.crypto.Cipher as C\n", "not_imported"),
    ("class Cipher {}\nimport javax.crypto.*;\n", "local_declaration"),
    ("", "not_imported"),
])
def test_import_decides_whether_the_type_is_the_platform_class(text, reason):
    code = Code.of(text + "x = Cipher.getInstance(a)", KOTLIN)
    assert import_reason(code, "Cipher", code.masked.index("Cipher.get")) == reason


def test_fully_qualified_names_need_no_import():
    code = Code.of("x = javax.crypto.Cipher.getInstance(a); y = other.Cipher.getInstance(a)", JAVA)
    first, second = (i for i in range(len(code.text)) if code.text.startswith("Cipher.get", i))
    assert import_reason(code, "Cipher", first) is None
    assert import_reason(code, "Cipher", second) == "other_qualifier"


def test_constants_fold_java_and_kotlin():
    java = Constants(Code.of('class A { private static final String M = "GCM";\n'
                             'static final String T = "AES/" + M + "/NoPadding"; String inst = "x"; }', JAVA))
    assert java.fold("T") == "AES/GCM/NoPadding" and java.fold("inst") is None and java.fold("A.T") == java.fold("T")
    kotlin = Constants(Code.of('const val A = "x"\nval B = A + "y"\nobject O { val C = "z" }\n'
                               'class K { val D = "w"\n fun f() { val E = "v" } }\n'
                               'val T = "$A/${B}"\n', KOTLIN))
    assert (kotlin.fold("B"), kotlin.fold("O.C"), kotlin.fold("D"), kotlin.fold("E"), kotlin.fold("T")) == \
        ("xy", "z", None, None, "x/xy")


def test_a_name_two_types_declare_folds_under_the_type_named_or_the_sites_own():
    text = ('object Sha { const val ALG = "H-512" }\nobject Aes { const val ALG = KeyProperties.KEY_ALGORITHM_AES }\n'
            'class Use { fun f() = Get.getInstance(Aes.ALG) }\n')
    c = Constants(Code.of(text, KOTLIN))
    assert (c.fold("Sha.ALG"), c.fold("Aes.ALG"), c.fold("ALG")) == ("H-512", "AES", None)
    assert c.fold("ALG", at=text.index("Sha {") + 6) == "H-512"


def test_a_local_assigned_once_in_the_sites_function_folds_and_one_reassigned_does_not():
    text = ('class A { void f() { String alg = "H1"; Get.getInstance(alg); }\n'
            ' void g() { String t = KeyStore.getDefaultType(); t = x; Get.getInstance(t); }\n'
            ' void h() { Get.getInstance(alg); } }')
    c = Constants(Code.of(text, JAVA))
    at = [i for i in range(len(text)) if text.startswith("Get.", i)]
    assert [c.fold(e, at=a) for e, a in zip(("alg", "t", "alg"), at)] == ["H1", None, None]
    assert c.fold("KeyStore.getDefaultType()") == "BKS"
    assert c.fold('"A/ECB/" + android.security.keystore.KeyProperties.ENCRYPTION_PADDING_RSA_OAEP') == "A/ECB/OAEPPadding"


def test_a_name_declared_twice_is_not_folded():
    c = Constants(Code.of('class A { static final String X = "a"; void f() { String X = "b"; } }', JAVA))
    assert c.fold("X") is None


def test_bundled_libraries_come_from_the_data_list():
    found = bundled(build_files(APP), read_libraries())
    assert [(b.artifact, b.providerName, b.version) for b in found] == [
        ("com.google.crypto.tink:tink-android", None, "1.12.0"), ("org.bouncycastle:bcprov-jdk18on", "BC", "1.78")]


@pytest.mark.parametrize("text, pins", [
    ("implementation 'g:a:1.2'\nimplementation \"g:a:1.10\"", {"g:a": "1.10"}),
    ("implementation \"g:a:$v\"\nimplementation 'g:b:' + v\nimplementation 'g:c:1.+'", {}),
    ("'g:a:b8c3fec3a59aac1aa04ccf4dad7179351e54ef7672f53f508151b614c131398a'", {}),
    ("implementation group: 'g', name: 'a', version: '2.0'", {"g:a": "2.0"}),
])
def test_a_pinned_version_is_a_literal_one(text, pins):
    assert pinned_versions([(Path("build.gradle"), text)]) == pins


def test_a_version_catalog_entry_takes_its_version_or_its_ref():
    toml = ('[versions]\nc = "2.5.3"\n[libraries]\nc = { module = "g:a", version.ref = "c" }\n'
            'd = { group = "g", name = "b", version = "1.0" }\ne = { module = "g:c", version.ref = "missing" }\n')
    assert pinned_versions([(Path("libs.versions.toml"), toml)]) == {"g:a": "2.5.3", "g:b": "1.0"}


def test_provider_registrations_need_the_platform_class():
    code = Code.of("import java.security.Security\nfun f() { Security.addProvider(P())\n"
                   "other.Security.addProvider(Q()) }", True)
    assert [(r.line, r.expr) for r in registrations(code, "A.kt")] == [(2, "P()")]


def test_sdk_levels_resolve_literals_and_named_properties(tmp_path):
    assert sdk_levels(build_files(APP)) == {"minSdk": 24, "targetSdk": 34}
    (tmp_path / "build.gradle.kts").write_text('plugins { id("com.android.application") }\n'
                                               'android { defaultConfig { minSdk = libs.versions.min.sdk.get().toInt()\n'
                                               'targetSdk = Versions.unknown } }')
    (tmp_path / "libs.versions.toml").write_text('[versions]\nmin-sdk = "26"\n')
    assert sdk_levels(build_files(tmp_path)) == {"minSdk": 26, "targetSdk": None}


def test_detect_drops_import_less_sites_and_skips_tests(run):
    manifest, probe, names = run
    found = detect(open_app(APP), probe.index.engine_types, lambda s: resolve(s, probe, names, manifest.providers))
    files = {s["file"] for s in found.sites}
    assert "src/test/java/demo/CryptoTest.java" not in files and found.testFiles == 1
    assert [(d["file"], d["reason"]) for d in found.dropped] == [("src/main/java/demo/Shadow.java", "not_imported")]
    assert found.folded == 5


def test_resolution_per_site(run):
    manifest, probe, names = run
    crypto = [s for s in detect(open_app(APP), probe.index.engine_types, lambda s: resolve(s, probe, names, manifest.providers)).sites if s["file"].endswith("Crypto.java")]
    assert [(s["line"], s["resolvedProvider"], s["resolvedAlgorithm"], s["resolution"]) for s in crypto] == [
        (12, "Slow", "AES/GCM/NoPadding", "explicit"), (17, "Fast", "SHA-256", "default"),
        (21, "Fast", "AES/GCM/NoPadding", "explicit"), (25, None, None, "unresolved_provider"),
        (31, "Bundled", "AES/GCM/NoPadding", "not_on_device")]


def test_default_resolution_follows_manifest_precedence(run):
    manifest, probe, names = run
    cipher, mac = _sites('Object c = Cipher.getInstance("aes/gcm/nopadding"); Object m = Mac.getInstance("HmacSHA256");',
                         probe)
    flipped = [ProviderEntry("Slow", 1, 2), ProviderEntry("Fast", 2, 2)]
    assert resolve(cipher, probe, names, manifest.providers)["resolvedProvider"] == "Fast"
    assert resolve(cipher, probe, names, flipped)["resolvedProvider"] == "Slow"
    assert resolve(mac, probe, names, manifest.providers)["resolvedProvider"] == "Slow"
    assert resolve(cipher, probe, names, manifest.providers)["resolvedAlgorithm"] == "AES/GCM/NoPadding"


def test_a_site_carries_its_canonical_name_and_key_size(run):
    manifest, probe, names = run
    [digest, cipher] = _sites('Object d = MessageDigest.getInstance("sha"); Object c = Cipher.getInstance("AES_256/GCM/PKCS7Padding");',
                              probe)
    assert {k: resolve(digest, probe, names, manifest.providers)[k] for k in ("resolvedAlgorithm", "resolution", "canonicalAlgorithm")} \
        == {"resolvedAlgorithm": "SHA-1", "resolution": "not_on_device", "canonicalAlgorithm": "SHA-1"}
    resolved = resolve(cipher, probe, names, manifest.providers)
    assert (resolved["canonicalAlgorithm"], resolved["canonicalKeySize"]) == ("AES/GCM/PKCS5Padding", 256)


def test_command_writes_the_app_folder(tmp_path):
    assert main(["--app", str(APP), "--device-results", str(with_results(tmp_path))]) == 0
    out = tmp_path / path_id(APP)
    docs = {n: json.loads((out / f"{n}.json").read_text()) for n in ("sites", "app", "scopes")}
    assert docs["app"]["pathId"] == out.name and docs["app"]["root"] == str(APP.resolve())
    assert len(docs["sites"]["sites"]) == 13 and len(docs["scopes"]["scopes"]) == 12
    assert docs["app"]["projectRoot"] == "." and docs["app"]["minSdk"] == 24 and docs["app"]["registers"][0]["expr"] == "new BundledProvider()"


def test_an_engine_type_the_probe_lacks_is_still_found_and_says_what_to_do(tmp_path):
    assert main(["--app", str(APP), "--device-results", str(with_results(tmp_path))]) == 0
    sites = json.loads((tmp_path / path_id(APP) / "sites.json").read_text())["sites"]
    [vault] = [s for s in sites if s["engineType"] == "KeyStore"]
    assert (vault["resolution"], vault["missing"], vault["resolvedProvider"]) == ("not_on_device", "KeyStore AndroidKeyStore", None)


def test_stops_not_on_device_stop_ends_the_command_after_the_app_folder_is_written(tmp_path, capsys):
    settings = tmp_path / "perfrepair.yaml"
    settings.write_text("stops: {not_on_device: stop}\n")
    device = with_results(tmp_path / "d")
    assert main(["--app", str(APP), "--device-results", str(device), "--perfrepair-config", str(settings)]) == 1
    err = capsys.readouterr().err.splitlines()
    assert [line.split(":")[1].strip() for line in err if line.startswith("error: ")] == ["not_on_device"]
    assert (device / path_id(APP) / "scopes.json").is_file()


def test_command_refuses_a_gate_failure(tmp_path, capsys):
    assert main(["--app", str(tmp_path), "--device-results", str(with_results(tmp_path))]) == 2
    assert "not_android_project" in capsys.readouterr().err


def test_an_argument_next_to_a_comment_is_still_a_literal(run):
    [site] = _sites('Object c = Cipher.getInstance(\n  "AES/GCM/NoPadding", // why\n  /* who */ "Fast");\n', run[1])
    assert (site.algorithm.expr, site.provider.expr) == ('"AES/GCM/NoPadding"', '"Fast"')
    assert (site.algorithm.literal, site.provider.literal) == ("AES/GCM/NoPadding", "Fast")


def test_a_kotlin_constant_with_a_trailing_comment_folds():
    assert Constants(Code.of('const val A = "x" // note\n', KOTLIN)).fold("A") == "x"


def test_one_expression_end_with_the_continuations_as_a_parameter():
    code = Code.of('val a = "x" +\n  "y"\nval b = 1\n', KOTLIN)
    assert code.text[8:code.expression_end(8, ("+",), ("+",))] == '"x" +\n  "y"'
    assert code.text[8:code.expression_end(8, (), ())] == '"x" +'
    java = Code.of('String a = "x"\n  + "y"; int b;', JAVA)
    assert java.text[10:java.expression_end(10, (), ())] == ' "x"\n  + "y"'


def test_a_name_providers_disagree_on_is_kept_as_name_conflict_not_a_stop(run):
    from dataclasses import replace as with_fields
    manifest, probe, names = run
    cipher = next(s for s in detect(open_app(APP), probe.index.engine_types, lambda s: s).sites
                  if s.engineType == "Cipher" and s.algorithm.literal)
    # the catalog's name wins over any alias, so only an uncatalogued spelling can conflict
    cipher = with_fields(cipher, algorithm=with_fields(cipher.algorithm, literal="NOPE/CBC/PKCS5Padding"))
    conflicted = with_fields(names, conflicts={("Cipher", "NOPE/CBC/PKCS5PADDING"): "P says one, Q another"})
    site = resolve(cipher, probe, conflicted, manifest.providers)
    assert site["resolution"] == "name_conflict" and site["resolvedProvider"] is None


def test_a_registration_records_its_call_and_position():
    code = Code.of("import java.security.Security;\nclass A { void f() { Security.insertProviderAt(Lib.make(), 1); "
                   "Security.addProvider(new P()); } }", JAVA)
    found = [(r.expr, r.call, r.position) for r in registrations(code, "A.java")]
    assert found == [("Lib.make()", "insertProviderAt", "1"), ("new P()", "addProvider", None)]


def test_a_name_no_provider_registers_in_an_app_shipping_none_is_absent_not_a_bundled_step(tmp_path, capsys):
    root = tmp_path / "app"
    shutil.copytree(APP, root)
    build = root / "build.gradle"
    build.write_text("\n".join(l for l in build.read_text().splitlines() if "bcprov" not in l) + "\n")
    assert main(["--device-results", str(with_results(tmp_path)), "--app", str(root)]) == 0
    [line] = [l for l in capsys.readouterr().err.splitlines() if l.startswith("warning: sites_not_on_device: KeyStore")]
    assert "absent on this device" in line and "providers.bundled" not in line


def test_a_legacy_ant_app_passes_the_gate_and_is_scanned(tmp_path):
    root = tmp_path / "ant"
    (root / "src" / "x").mkdir(parents=True)
    (root / "AndroidManifest.xml").write_text('<manifest package="legacy.app" />')
    (root / "project.properties").write_text("target=android-19\n")
    (root / "src" / "x" / "A.java").write_text("import javax.crypto.Cipher;\nclass A { void f() throws Exception "
                                              "{ Cipher.getInstance(\"AES/GCM/NoPadding\"); } }\n")
    assert project_roots(tmp_path) == ["ant"] and [a.projectRoot for a in open_apps(root)] == ["."]
    device = with_results(tmp_path / "d")
    assert main(["--device-results", str(device), "--app", str(root)]) == 0
    sites = json.loads((device / path_id(root) / "sites.json").read_text())["sites"]
    assert [s["engineType"] for s in sites] == ["Cipher"]
