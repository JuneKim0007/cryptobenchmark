"""app/facts/target_set.py: root and path entries, inline or a targets file, merged by path then applicationId."""
import pytest
import yaml
from perfrepair.app.facts.target_set import TARGETS_SCHEMA_VERSION, resolve_targets
from cryptobench.shared.errors.input_error import InputError
from testkit.files import tree


def app(root, app_id="x.app"):
    return tree(root, {"settings.gradle": "", "app/build.gradle": f"apply plugin: 'com.android.application'\n"
                       f"android {{ defaultConfig {{ applicationId '{app_id}' }} }}\n"})


def lib(root):
    return tree(root, {"build.gradle": "plugins { id 'com.android.library' }\n", "src/main/AndroidManifest.xml": "<manifest/>"})


@pytest.fixture
def corpus(tmp_path):
    base = tmp_path / "corpus"
    app(base / "one", "x.one")
    lib(base / "proj" / "lib-common")
    app(base / "proj" / "client", "x.client")
    tree(base / "readme", {"README.md": "x"})
    tree(base / "manifest", {"AndroidManifest.xml": "<manifest/>"})
    return base


def settings(tmp_path):
    return tmp_path / "perfrepair.yaml"


def resolved(tmp_path, entries):
    """The apps (folder, kind, perf mode, entry), the skips (folder, kind, reason, stops) and the warnings, {tmp} for the folder; or the
    refusal."""
    def plain(value):
        return str(value).replace(str(tmp_path.resolve()), "{tmp}").replace(str(tmp_path), "{tmp}")

    try:
        found = resolve_targets(entries, settings(tmp_path))
    except InputError as e:
        return plain(e)
    return ([(t.path.name, t.kind.kind, t.perfMode and t.perfMode.name, {k: plain(v) for k, v in t.entry.items()}) for t in found.apps],
            [(s.path.name, s.kind, plain(s.reason), s.stops) for s in found.skipped], [plain(w) for w in found.warnings])


def no_app_root(tmp_path):
    lib(tmp_path / "libs" / "a")


def elsewhere(tmp_path):
    app(tmp_path / "elsewhere", "x.out")


def copy_of_one(tmp_path):
    app(tmp_path / "copy", "x.one")


def targets_file(tmp_path):
    (tmp_path / "lists").mkdir()
    (tmp_path / "lists" / "targets.yaml").write_text(yaml.safe_dump([{"root": "../corpus/proj"}, "../corpus/one"]))


def bad_file(tmp_path):
    (tmp_path / "bad.yaml").write_text("- {name: x}\n")


ROOT = {"root": "{tmp}/corpus"}
LIB_SKIP, MANIFEST_SKIP = ("lib-common", "library", "library", False), ("manifest", "unknown_layout", "manifest_only", False)


# id, more folders beside the corpus, the targets (entries, {tmp} an absolute path, or a targets file)
# -> (apps, skips, warnings) or the refusal
@pytest.mark.parametrize("more, entries, outcome", [
    pytest.param(None, [{"root": "corpus", "perfMode": ["latency"]}],
                 ([("one", "app", "latency", ROOT), ("client", "app", "latency", ROOT)], [MANIFEST_SKIP, LIB_SKIP], []),
                 id="a-root-finds-its-apps-and-records-the-rest"),
    pytest.param(no_app_root, [{"root": "libs"}],
                 ([], [("a", "library", "library", False)], ["apps.targets root {tmp}/libs holds no app (1 candidates, none an app)"]),
                 id="a-root-without-an-app-is-a-warning"),
    pytest.param(elsewhere, ["{tmp}/elsewhere", {"path": "corpus/proj/lib-common"}, "corpus/readme", "nope"],
                 ([("elsewhere", "app", None, {"path": "{tmp}/elsewhere"}),
                   ("lib-common", "library", None, {"path": "{tmp}/corpus/proj/lib-common"})],
                  [("readme", "not_android", "not_android", True), ("nope", "missing", "not a folder", True)], []),
                 id="a-path-is-that-folder-a-library-allowed-a-non-app-a-stop"),
    pytest.param(copy_of_one, [{"path": "corpus/one", "perfMode": "all"}, {"root": "corpus"}, "copy"],
                 ([("one", "app", "generic", {"path": "{tmp}/corpus/one"}), ("client", "app", None, ROOT)],
                  [MANIFEST_SKIP, ("one", "app", "duplicate_of: {tmp}/corpus/one", False), LIB_SKIP,
                   ("copy", "app", "duplicate_of: {tmp}/corpus/one", False)], []),
                 id="duplicates-merge-by-path-then-by-application-id"),
    pytest.param(targets_file, "lists/targets.yaml",
                 ([("client", "app", None, {"root": "{tmp}/corpus/proj"}), ("one", "app", None, {"path": "{tmp}/corpus/one"})],
                  [LIB_SKIP], []),
                 id="a-targets-file-resolves-against-its-own-folder"),
    pytest.param(None, "absent.yaml", "missing_file: apps.targets file {tmp}/absent.yaml", id="a-missing-targets-file"),
    pytest.param(bad_file, "bad.yaml",
                 "invalid: apps.targets file {tmp}/bad.yaml, a list of paths, {path: ...} or {root: ...} each with an "
                 "optional perfMode, or a targets file", id="a-bad-targets-file"),
])
def test_resolve_targets(tmp_path, corpus, more, entries, outcome):
    if more:
        more(tmp_path)
    if isinstance(entries, list):
        entries = [e.replace("{tmp}", str(tmp_path)) if isinstance(e, str) else e for e in entries]
    assert resolved(tmp_path, entries) == outcome


def test_the_document_lists_every_app_and_skip(tmp_path, corpus):
    doc = resolve_targets([{"root": "corpus"}], settings(tmp_path)).document()
    assert doc["schemaVersion"] == TARGETS_SCHEMA_VERSION
    assert doc["apps"][1] == {"path": str((corpus / "proj" / "client").resolve()), "kind": "app",
                              "applicationId": "x.client", "entry": {"root": str(corpus)}, "perfMode": None}
    assert {"path", "kind", "reason", "entry"} == set(doc["skipped"][0])
