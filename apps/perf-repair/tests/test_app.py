import json
import logging
import shutil
import os
from pathlib import Path

import pytest

from perfrepair.app import __main__ as app_command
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
from cryptobench.shared.results.manifest import ProviderEntry
from perfrepair.source.language import JAVA, KOTLIN
from perfrepair.source.code import Code
from perfrepair.source.lexer import literal
from perfrepair.app.facts.path_id import path_id
from testkit.flows.perf_repair.recorded import with_results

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


def symlinked_out(tmp_path):
    root = _android(tmp_path / "app")
    os.symlink(tmp_path, root / "src" / "main" / "java" / "out")
    return root


def gradle_only(tmp_path, manifest=False):
    (tmp_path / "build.gradle").write_text("")
    if manifest:
        (tmp_path / "AndroidManifest.xml").write_text("<manifest/>")
    return tmp_path


def oversized(tmp_path):
    root = _android(tmp_path)
    (root / "src" / "main" / "java" / "A.java").write_text("x" * 100)
    return root


def web(tmp_path):
    (tmp_path / "web" / "src").mkdir(parents=True)
    (tmp_path / "web" / "package.json").write_text("{}")
    return tmp_path


def linked_outside(tmp_path):
    _android(tmp_path / "outside")
    (tmp_path / "app").mkdir()
    os.symlink(tmp_path / "outside", tmp_path / "app" / "android")
    return tmp_path / "app"


# id, the folder (given tmp_path), the gate, the refusal's reason (None: it opens) and the file count it opens with
GATE = [
    ("accepts-an-android-project", lambda t: APP, open_app, None, None),
    ("refuses-a-missing-folder", lambda t: t / "missing", open_app, "not_a_directory", None),
    ("refuses-an-empty-folder", lambda t: t, open_app, "not_android_project", None),
    ("needs-a-manifest-or-a-source-set", gradle_only, open_app, "not_android_project", None),
    ("a-manifest-beside-the-build-file-is-enough", lambda t: gradle_only(t, True), open_app, None, 2),
    ("refuses-a-symlink-out-of-the-root", symlinked_out, open_app, "escapes_root", None),
    ("caps-the-source-size", oversized, lambda r: open_app(r, max_source_bytes=50), "too_large", None),
    ("no-root-is-not-an-android-project", web, open_apps, "not_android_project", None),
    ("roots-never-follow-a-symlink-out-of-the-folder", linked_outside, open_apps, "escapes_root", None),
]


@pytest.mark.parametrize("folder, gate, reason, files", [pytest.param(*row[1:], id=row[0]) for row in GATE])
def test_gate(tmp_path, folder, gate, reason, files):
    root = folder(tmp_path)
    if reason:
        with pytest.raises(GateError) as e:
            gate(root)
        assert e.value.reason == reason
        return
    app = gate(root)
    assert (app.path, app.files if files else app.files > 0) == (root.resolve(), files or True)


def top_level(tmp_path):
    _android(tmp_path / "app")
    (tmp_path / "app" / "lib").mkdir()
    (tmp_path / "app" / "lib" / "settings.gradle").write_text("")
    return tmp_path / "app"


def bare(tmp_path):
    (tmp_path / "bare" / "mod").mkdir(parents=True)
    (tmp_path / "bare" / "build.gradle").write_text("")
    _android(tmp_path / "bare" / "mod")
    return tmp_path / "bare"


def nested(tmp_path):
    _android(tmp_path / "one")
    (tmp_path / "deep" / "two" / "src" / "main" / "kotlin").mkdir(parents=True)
    (tmp_path / "deep" / "two" / "build.gradle.kts").write_text("")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "build.gradle").write_text("")
    _android(tmp_path / "build" / "skipped")
    return tmp_path


def deep(tmp_path, under=""):
    _android(tmp_path / "a" / "b" / "c" / "d" / "e")
    return tmp_path / under


def ant(tmp_path):
    root = tmp_path / "ant"
    (root / "src" / "x").mkdir(parents=True)
    (root / "AndroidManifest.xml").write_text('<manifest package="legacy.app" />')
    (root / "project.properties").write_text("target=android-19\n")
    (root / "src" / "x" / "A.java").write_text("import javax.crypto.Cipher;\nclass A { void f() throws Exception "
                                              "{ Cipher.getInstance(\"AES/GCM/NoPadding\"); } }\n")
    return tmp_path


# id, the folder (given tmp_path), its project roots, the apps open_apps opens there (None: not asked)
ROOTS = [
    ("top-level-is-the-folder-itself", top_level, ["."], None),
    ("a-bare-build-file-above-a-module", bare, ["."], None),
    ("nested-and-several", nested, ["deep/two", "one"], ["deep/two", "one"]),
    ("stop-at-the-depth-bound", deep, [], None),
    ("one-level-closer-is-within-it", lambda t: deep(t, "a"), ["b/c/d/e"], None),
    ("a-legacy-ant-app", ant, ["ant"], None),
    ("a-legacy-ant-app-opens-at-its-root", lambda t: ant(t) / "ant", ["."], ["."]),
]


@pytest.mark.parametrize("folder, roots, opened", [pytest.param(*row[1:], id=row[0]) for row in ROOTS])
def test_roots(tmp_path, folder, roots, opened):
    root = folder(tmp_path)
    assert project_roots(root) == roots
    if opened is not None:
        assert [a.projectRoot for a in open_apps(root)] == opened


def site_of(text, language=JAVA):
    return lambda probe: _sites(text, probe, language)


# id, the sites read from a source (given the probe), its value
SITES = [
    ("calls-inside-comments-and-strings-are-not-sites", lambda p: [(s.engineType, s.line) for s in _sites(
        'class A {\n  // Object a = Cipher.getInstance("AES/GCM/NoPadding");\n  /* Object b = Mac.getInstance("HmacSHA256"); */\n'
        '  String s = "Mac.getInstance(x)"; Object c = Mac.getInstance("HmacSHA256");\n}\n', p)], [("Mac", 4)]),
    ("a-call-split-across-lines-keeps-its-exact-text", lambda p: [(s.line, s.algorithm.literal, s.provider.literal, s.call) for s in _sites(
        'val c = Cipher\n    .getInstance(\n  "AES/GCM/NoPadding",\n "Fast")\n', p, KOTLIN)],
     [(1, "AES/GCM/NoPadding", "Fast", 'Cipher\n    .getInstance(\n  "AES/GCM/NoPadding",\n "Fast")')]),
    ("an-argument-next-to-a-comment-is-still-a-literal", lambda p: [(s.algorithm.expr, s.provider.expr, s.algorithm.literal, s.provider.literal)
                                                                   for s in _sites('Object c = Cipher.getInstance(\n  "AES/GCM/NoPadding", // why\n  /* who */ "Fast");\n', p)],
     [('"AES/GCM/NoPadding"', '"Fast"', "AES/GCM/NoPadding", "Fast")]),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in SITES])
def test_sites(run, read, value):
    assert read(run[1]) == value


# id, the source before the call, the language, which Cipher.get occurrence, the import reason (None: the platform class)
IMPORTS = [
    *((f"kotlin-{reason or 'platform'}-{n}", text + "x = Cipher.getInstance(a)", KOTLIN, 0, reason) for n, (text, reason) in enumerate([
        ("import javax.crypto.Cipher;\n", None), ("import javax.crypto.*;\n", None), ("import com.other.Cipher;\n", "other_import"),
        ("import javax.crypto.Cipher as C\n", "not_imported"), ("class Cipher {}\nimport javax.crypto.*;\n", "local_declaration"),
        ("", "not_imported")])),
    ("a-fully-qualified-name-needs-no-import", "x = javax.crypto.Cipher.getInstance(a); y = other.Cipher.getInstance(a)", JAVA, 0, None),
    ("another-qualifier-is-not-the-platform-class", "x = javax.crypto.Cipher.getInstance(a); y = other.Cipher.getInstance(a)", JAVA, 1, "other_qualifier"),
]


@pytest.mark.parametrize("text, language, nth, reason", [pytest.param(*row[1:], id=row[0]) for row in IMPORTS])
def test_import_reason(text, language, nth, reason):
    code = Code.of(text, language)
    at = [i for i in range(len(code.text)) if code.text.startswith("Cipher.get", i) and code.masked[i] == "C"][nth]
    assert import_reason(code, "Cipher", at) == reason


JAVA_CONSTANTS = 'class A { private static final String M = "GCM";\nstatic final String T = "AES/" + M + "/NoPadding"; String inst = "x"; }'
KOTLIN_CONSTANTS = ('const val A = "x"\nval B = A + "y"\nobject O { val C = "z" }\nclass K { val D = "w"\n fun f() { val E = "v" } }\n'
                    'val T = "$A/${B}"\n')
TWO_TYPES = ('object Sha { const val ALG = "H-512" }\nobject Aes { const val ALG = KeyProperties.KEY_ALGORITHM_AES }\n'
             'class Use { fun f() = Get.getInstance(Aes.ALG) }\n')
LOCALS = ('class A { void f() { String alg = "H1"; Get.getInstance(alg); }\n'
          ' void g() { String t = KeyStore.getDefaultType(); t = x; Get.getInstance(t); }\n void h() { Get.getInstance(alg); } }')


def nth_get(text, n):
    return [i for i in range(len(text)) if text.startswith("Get.", i)][n]


# id, the source, its language, the expression folded, where (None: nowhere in particular), its value (None: not folded)
FOLDS = [
    *((f"java-{expr}", JAVA_CONSTANTS, JAVA, expr, None, value) for expr, value in (("T", "AES/GCM/NoPadding"), ("inst", None), ("A.T", "AES/GCM/NoPadding"))),
    *((f"kotlin-{expr}", KOTLIN_CONSTANTS, KOTLIN, expr, None, value)
      for expr, value in (("B", "xy"), ("O.C", "z"), ("D", None), ("E", None), ("T", "x/xy"))),
    *((f"two-types-{expr}", TWO_TYPES, KOTLIN, expr, None, value) for expr, value in (("Sha.ALG", "H-512"), ("Aes.ALG", "AES"), ("ALG", None))),
    ("two-types-the-sites-own", TWO_TYPES, KOTLIN, "ALG", TWO_TYPES.index("Sha {") + 6, "H-512"),
    ("a-local-assigned-once-in-the-sites-function", LOCALS, JAVA, "alg", nth_get(LOCALS, 0), "H1"),
    ("a-local-reassigned", LOCALS, JAVA, "t", nth_get(LOCALS, 1), None),
    ("a-local-of-another-function", LOCALS, JAVA, "alg", nth_get(LOCALS, 2), None),
    ("the-default-keystore-type", LOCALS, JAVA, "KeyStore.getDefaultType()", None, "BKS"),
    ("a-platform-constant-in-a-concatenation", LOCALS, JAVA, '"A/ECB/" + android.security.keystore.KeyProperties.ENCRYPTION_PADDING_RSA_OAEP', None,
     "A/ECB/OAEPPadding"),
    ("a-name-declared-twice-is-not-folded", 'class A { static final String X = "a"; void f() { String X = "b"; } }', JAVA, "X", None, None),
    ("a-kotlin-constant-with-a-trailing-comment-folds", 'const val A = "x" // note\n', KOTLIN, "A", None, "x"),
]


@pytest.mark.parametrize("text, language, expr, at, value", [pytest.param(*row[1:], id=row[0]) for row in FOLDS])
def test_fold(text, language, expr, at, value):
    c = Constants(Code.of(text, language))
    assert (c.fold(expr) if at is None else c.fold(expr, at=at)) == value


# id, the build file, its text, the pinned versions
PINS = [
    ("the-last-literal-wins", "build.gradle", "implementation 'g:a:1.2'\nimplementation \"g:a:1.10\"", {"g:a": "1.10"}),
    ("a-variable-a-concatenation-or-a-range-is-no-pin", "build.gradle", "implementation \"g:a:$v\"\nimplementation 'g:b:' + v\nimplementation 'g:c:1.+'", {}),
    ("a-hash-is-no-version", "build.gradle", "'g:a:b8c3fec3a59aac1aa04ccf4dad7179351e54ef7672f53f508151b614c131398a'", {}),
    ("the-map-form", "build.gradle", "implementation group: 'g', name: 'a', version: '2.0'", {"g:a": "2.0"}),
    ("a-version-catalog-entry-takes-its-version-or-its-ref", "libs.versions.toml",
     '[versions]\nc = "2.5.3"\n[libraries]\nc = { module = "g:a", version.ref = "c" }\nd = { group = "g", name = "b", version = "1.0" }\n'
     'e = { module = "g:c", version.ref = "missing" }\n', {"g:a": "2.5.3", "g:b": "1.0"}),
]


@pytest.mark.parametrize("name, text, pins", [pytest.param(*row[1:], id=row[0]) for row in PINS])
def test_pinned_versions(name, text, pins):
    assert pinned_versions([(Path(name), text)]) == pins


# id, the source, the file, the registrations (line, expr, call, position)
REGISTRATIONS = [
    ("they-need-the-platform-class", "import java.security.Security\nfun f() { Security.addProvider(P())\nother.Security.addProvider(Q()) }", "A.kt",
     [(2, "P()", "addProvider", None)]),
    ("each-records-its-call-and-position", "import java.security.Security;\nclass A { void f() { Security.insertProviderAt(Lib.make(), 1); "
     "Security.addProvider(new P()); } }", "A.java", [(2, "Lib.make()", "insertProviderAt", "1"), (2, "new P()", "addProvider", None)]),
]


@pytest.mark.parametrize("text, file, found", [pytest.param(*row[1:], id=row[0]) for row in REGISTRATIONS])
def test_registrations(text, file, found):
    code = Code.of(text, file.endswith(".kt"))
    assert [(r.line, r.expr, r.call, r.position) for r in registrations(code, file)] == found


def resolved(run, text, keys, providers=None):
    manifest, probe, names = run
    return [{k: resolve(s, probe, names, providers or manifest.providers)[k] for k in keys} for s in _sites(text, probe)]


PRECEDENCE = 'Object c = Cipher.getInstance("aes/gcm/nopadding"); Object m = Mac.getInstance("HmacSHA256");'

# id, the read (given the run), its value
RESOLVE = [
    ("default-resolution-follows-manifest-precedence", lambda r: resolved(r, PRECEDENCE, ("resolvedProvider", "resolvedAlgorithm")),
     [{"resolvedProvider": "Fast", "resolvedAlgorithm": "AES/GCM/NoPadding"}, {"resolvedProvider": "Slow", "resolvedAlgorithm": "HmacSHA256"}]),
    ("flipped-precedence", lambda r: resolved(r, PRECEDENCE, ("resolvedProvider",), [ProviderEntry("Slow", 1, 2), ProviderEntry("Fast", 2, 2)])[:1],
     [{"resolvedProvider": "Slow"}]),
    ("a-site-carries-its-canonical-name", lambda r: resolved(r, 'Object d = MessageDigest.getInstance("sha");',
                                                             ("resolvedAlgorithm", "resolution", "canonicalAlgorithm", "canonicalKeySize")),
     [{"resolvedAlgorithm": "SHA-1", "resolution": "not_on_device", "canonicalAlgorithm": "SHA-1", "canonicalKeySize": None}]),
    ("a-site-carries-its-canonical-key-size", lambda r: resolved(r, 'Object c = Cipher.getInstance("AES_256/GCM/PKCS7Padding");',
                                                                 ("canonicalAlgorithm", "canonicalKeySize")),
     [{"canonicalAlgorithm": "AES/GCM/PKCS5Padding", "canonicalKeySize": 256}]),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in RESOLVE])
def test_resolve(run, read, value):
    assert read(run) == value


def two_roots(tmp_path):
    src = tmp_path / "src"
    for rel in ("android", "android_donation"):
        _android(src / rel)
        (src / rel / "src" / "main" / "java" / "A.java").write_text("import javax.crypto.Cipher;\nclass A { void f() { Cipher.getInstance(\"AES\"); } }\n")
    return src


def without_bcprov(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(APP, root)
    build = root / "build.gradle"
    build.write_text("\n".join(line for line in build.read_text().splitlines() if "bcprov" not in line) + "\n")
    return root


def out_of(device, app):
    out = device / path_id(app)
    return lambda name: json.loads((out / f"{name}.json").read_text())


def units(device, src):
    return [(json.loads((device / f"{path_id(src)}.{rel}" / "app.json").read_text())["projectRoot"],
             json.loads((device / f"{path_id(src)}.{rel}" / "scopes.json").read_text())["app"]) for rel in ("android", "android_donation")]


def app_folder(device, app):
    docs = out_of(device, app)
    found = docs("app")
    return (found["pathId"], found["root"], len(docs("sites")["sites"]), len(docs("scopes")["scopes"]), found["projectRoot"], found["minSdk"],
            found["registers"][0]["expr"], [(s["resolution"], s["missing"], s["resolvedProvider"]) for s in docs("sites")["sites"] if s["engineType"] == "KeyStore"])


# id, the app (given tmp_path), perfrepair.yaml, the exit, the read of (device folder, app, stderr), its value (a callable takes device and app)
COMMAND = [
    ("writes-the-app-folder", lambda t: APP, None, 0, lambda d, a, err: app_folder(d, a),
     (path_id(APP), str(APP.resolve()), 13, 12, ".", 24, "new BundledProvider()", [("not_on_device", "KeyStore AndroidKeyStore", None)])),
    ("writes-one-unit-per-root", two_roots, None, 0, lambda d, a, err: units(d, a),
     lambda d, a: [(rel, f"{path_id(a)}.{rel}") for rel in ("android", "android_donation")]),
    ("stops-not-on-device-stop-ends-the-command-after-the-app-folder-is-written", lambda t: APP, "stops: {not_on_device: stop}\n", 1,
     lambda d, a, err: ([line.split(":")[1].strip() for line in err.splitlines() if line.startswith("error: ")], (d / path_id(a) / "scopes.json").is_file()),
     (["not_on_device"], True)),
    ("refuses-a-gate-failure", lambda t: t / "empty", None, 2, lambda d, a, err: [line for line in err.splitlines() if "not_android_project" in line],
     lambda d, a: [f"error: not_android_project: {a}: no settings.gradle(.kts), build.gradle(.kts) beside an Android source set, or Ant project, "
                   "within 4 levels"]),
    ("a-name-no-provider-registers-in-an-app-shipping-none-is-absent-not-a-bundled-step", without_bcprov, None, 0,
     lambda d, a, err: [("absent on this device" in line, "providers.bundled" in line) for line in err.splitlines()
                        if line.startswith("warning: sites_not_on_device: KeyStore")], [(True, False)]),
    ("a-legacy-ant-app-is-scanned", lambda t: ant(t) / "ant", None, 0, lambda d, a, err: [s["engineType"] for s in out_of(d, a)("sites")["sites"]], ["Cipher"]),
]


@pytest.mark.parametrize("app, settings, code, read, value", [pytest.param(*row[1:], id=row[0]) for row in COMMAND])
def test_command(tmp_path, capsys, app, settings, code, read, value):
    root = app(tmp_path)
    root.mkdir(exist_ok=True)
    device = with_results(tmp_path / "d")
    extra = []
    if settings:
        (tmp_path / "perfrepair.yaml").write_text(settings)
        extra = ["--perfrepair-config", str(tmp_path / "perfrepair.yaml")]
    capsys.readouterr()
    assert main(["--app", str(root), "--device-results", str(device), *extra]) == code
    assert read(device, root, capsys.readouterr().err) == (value(device, root) if callable(value) else value)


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


def test_bundled_libraries_come_from_the_data_list():
    found = bundled(build_files(APP), read_libraries())
    assert [(b.artifact, b.providerName, b.version) for b in found] == [
        ("com.google.crypto.tink:tink-android", None, "1.12.0"), ("org.bouncycastle:bcprov-jdk18on", "BC", "1.78")]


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


def colliding(patch):
    patch.setattr(app_command, "unit_id", lambda pid, _root: pid)


def a_refused_folder_name(patch):
    def refused(_device, name):
        raise ValueError(f"app name {name!r}: refused")
    patch.setattr(app_command, "app_dir", refused)


USAGE_LINE = "usage: perfrepair.app"
# id, the change -> the exit, the stderr lines that start a line, a usage line up to its options and an app name up to its quote
USAGE = [
    ("colliding-project-roots", colliding, (2, [USAGE_LINE, "perfrepair.app: error: {app}: project roots ['android', 'android_donation'] collide as "
                                                            "unit names"])),
    ("a-refused-app-folder-name", a_refused_folder_name, (2, [USAGE_LINE, "perfrepair.app: error: app name "])),
]


@pytest.mark.parametrize("change, value", [pytest.param(*row[1:], id=row[0]) for row in USAGE])
def test_a_usage_refusal(tmp_path, capsys, monkeypatch, change, value):
    root, device = two_roots(tmp_path), with_results(tmp_path / "d")
    change(monkeypatch)
    capsys.readouterr()
    try:
        code = main(["--app", str(root), "--device-results", str(device)])
    except SystemExit as e:
        code = e.code
    err = capsys.readouterr().err.replace(str(root), "{app}")
    lines = [line.split(" [", 1)[0] if line.startswith("usage:") else line.split("'", 1)[0] if "app name" in line else line
             for line in err.splitlines() if line.strip() and not line.startswith(" ")]
    assert (code, lines) == value
