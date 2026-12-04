"""authored.read: the files a global.yaml names, against its folder; a composition is the document CheckConfigKt resolved, asked once per
file; a flat file starts no JVM; the bundled list is refused only where it is read. Kotlin reads beside-authored.json and
bundled-cases.json too."""
import json
from pathlib import Path

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.settings import authored, bundled
from testkit.fakes.gradle import fake_gradle
from testkit import repo_files

BESIDE = json.loads((repo_files.DOCUMENTS / "beside-authored.json").read_text())
BUNDLED = json.loads((repo_files.DOCUMENTS / "bundled-cases.json").read_text())
RESOLVED = {"schemaVersion": 1, "selection": {"testSet": "sets/a.yaml"}, "run": {"orderSeed": 1, "passes": {"energy": {"samples": 2}}}}
SOURCES = [{"path": "base.yaml", "sha256": "a"}, {"path": "energy.yaml", "sha256": "b"}]


def check_config(arguments):
    return yaml.safe_dump([{"global": arguments, "testSet": "t.yaml", "bundled": [], "resolved": RESOLVED, "sources": SOURCES}]).splitlines()


def read_twice(t):
    """A composition read again through another spelling of its path."""
    (t / "sub").mkdir()
    given = authored.read(t / "global.yaml")
    authored.read(t / "sub/../global.yaml")
    return given.document, given.own, given.layers, given.test_set


# id, global.yaml (None: absent), the read of it, its value (a path as "{t}/..." or "{home}/...") or (error, pattern); the JVM calls
ROWS = [
    ("named-against-global", "selection: {testSet: sets/a.yaml, knownVectors: ~/mine.yaml}\n",
     lambda t: (authored.read(t / "global.yaml").test_set, authored.read(t / "global.yaml").known_vectors), ("{t}/sets/a.yaml", "{home}/mine.yaml"), 0),
    ("nothing-named", "schemaVersion: 1\n", lambda t: (lambda g: (g.test_set, g.known_vectors, g.bundled))(authored.read(t / "global.yaml")), (None, None, []), 0),
    ("bad-bundled-test-set-read", "schemaVersion: 1\nselection: {testSet: a.yaml}\nproviders: {bundled: [{create: a.B}]}\n",
     lambda t: authored.read(t / "global.yaml").test_set, "{t}/a.yaml", 0),
    ("bad-bundled-refused-where-read", "schemaVersion: 1\nselection: {testSet: a.yaml}\nproviders: {bundled: [{create: a.B}]}\n",
     lambda t: authored.read(t / "global.yaml").bundled, (bundled.BundledError, r"^missing_field: {t}/global.yaml: artifact at providers.bundled\[0\]$"), 0),
    ("missing-global", None, lambda t: authored.read(t / "absent.yaml"), (InputError, "^missing_file: "), 0),
    ("composition-once-per-file", "schemaVersion: 1\nlayers: [base.yaml, overlay.yaml]\n", read_twice,
     (RESOLVED, {"schemaVersion": 1, "layers": ["base.yaml", "overlay.yaml"]}, tuple(SOURCES), "{t}/sets/a.yaml"), 1),
    ("flat-no-jvm", "schemaVersion: 1\nrun: {orderSeed: 1}\n", lambda t: (lambda g: (g.document, g.own, g.layers))(authored.read(t / "global.yaml")),
     ({"schemaVersion": 1, "run": {"orderSeed": 1}},) * 2 + ((),), 0),
]


def placed(value, t):
    if isinstance(value, str):
        return Path(value.format(t=t, home=Path.home())) if value.startswith("{") else value
    if isinstance(value, tuple):
        return tuple(placed(v, t) for v in value)
    return value


@pytest.mark.parametrize("text, read, expected, jvm_calls", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_authored_read(tmp_path, monkeypatch, text, read, expected, jvm_calls):
    calls = fake_gradle(monkeypatch, CheckConfigKt=check_config)
    if text is not None:
        (tmp_path / "global.yaml").write_text(text)
    if isinstance(expected, tuple) and isinstance(expected[0], type):
        with pytest.raises(expected[0], match=expected[1].format(t=tmp_path)):
            read(tmp_path)
    else:
        assert read(tmp_path) == placed(expected, tmp_path)
    assert len(calls) == jvm_calls


@pytest.mark.parametrize("case", BESIDE["cases"], ids=lambda case: case["value"])
def test_the_test_set_path_is_kotlins_beside_authored(case):
    # location parity: pathlib drops a "." part that java.io.File keeps
    assert paths.beside(BESIDE["settingsFile"], case["value"]) == Path(case["path"])
    assert authored.Authored(Path(BESIDE["settingsFile"]), {"selection": {"testSet": case["value"]}}).test_set == Path(case["path"])


@pytest.mark.parametrize("case", BUNDLED["cases"], ids=lambda case: case["name"])
def test_each_bundled_case_has_kotlins_code(case):
    try:
        bundled.entries({"providers": case["providers"]}, "global.yaml")
        code = None
    except bundled.BundledError as refused:
        code = refused.code
    assert code == case["code"]
