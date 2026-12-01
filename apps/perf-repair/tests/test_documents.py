"""dto/document.py and dto/coded.py: the one schemaVersion check, its error type, the one wording Kotlin gives."""
import importlib
import re
import pkgutil

import pytest

import perfrepair
from cryptobench.shared.catalogue.names import NAMES_DOC, NamesError
from cryptobench.shared.errors.input_error import InputError
from perfrepair.dto.decision import OUTBOX_RECORD_DOC
from cryptobench.shared.document.document import DocumentKind, parse_yaml, read_yaml
from perfrepair.dto.site import SCOPES_DOC
from cryptobench.shared.document.versioned import read_versioned
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.errors.coded import code_of
from cryptobench.shared.log import event
from cryptobench.shared.stop.codes import CODES


def _kinds() -> list[DocumentKind]:
    # events.jsonl's kind moved with the event log into the library
    found = {id(event.EVENT_DOC): event.EVENT_DOC}
    for info in pkgutil.walk_packages(perfrepair.__path__, "perfrepair."):
        if info.name.endswith("__main__"):
            continue
        try:
            module = importlib.import_module(info.name)
        except ImportError:
            continue
        found.update({id(v): v for v in vars(module).values() if isinstance(v, DocumentKind)})
    return list(found.values())


def test_every_kind_s_code_is_in_the_table():
    # every kind refuses with these two codes; perf-repair reads their stops entries
    kinds = _kinds()
    assert len(kinds) >= 30
    assert {"missing_field", "unsupported_schema_version"} <= set(CODES)


def versioned(tmp_path, version):
    return read_versioned(SCOPES_DOC, write_json(tmp_path / "scopes.json", {"schemaVersion": version, "scopes": []}))["scopes"]


# id, the check (given tmp_path), the refusal (type, pattern) or None, its value when it passes
# id, the check (given tmp_path), the refusal: its type and line (its code first)
REFUSED = [
    ("a-wrong-version-raises-the-kind-s-error-with-the-file-name", lambda t: NAMES_DOC.check({"schemaVersion": 1}, t / "n.yaml"),
     (NamesError, r"^unsupported_schema_version: n.yaml: 1, this build reads 2$")),
    *((f"an-absent-or-non-number-version-is-missing-field-{name}", lambda t, doc=doc: OUTBOX_RECORD_DOC.check(doc),
       (InputError, r"^missing_field: outbox record: schemaVersion$"))
      for name, doc in (("absent", {}), ("none", {"schemaVersion": None}), ("str", {"schemaVersion": "1"}), ("bool", {"schemaVersion": True}))),
    ("a-float-version-that-differs", lambda t: OUTBOX_RECORD_DOC.check({"schemaVersion": 1.5}),
     (InputError, rf"^unsupported_schema_version: outbox record: 1.5, this build reads {OUTBOX_RECORD_DOC.version}$")),
    ("read-versioned-checks-after-loading", lambda t: versioned(t, "6"), (InputError, r"^missing_field: scopes.json: schemaVersion$")),
]


@pytest.mark.parametrize("check, refusal", [pytest.param(*row[1:], id=row[0]) for row in REFUSED])
def test_check_refused(tmp_path, check, refusal):
    with pytest.raises(refusal[0], match=refusal[1]) as e:
        check(tmp_path)
    assert getattr(e.value, "code", code_of(e.value)) == refusal[1].removeprefix("^").split(":")[0]


@pytest.mark.parametrize("check, value", [
    pytest.param(lambda t: OUTBOX_RECORD_DOC.check({"schemaVersion": float(OUTBOX_RECORD_DOC.version)}),
                 {"schemaVersion": float(OUTBOX_RECORD_DOC.version)},
                 id="a-float-version-is-compared-as-a-number"),
    pytest.param(lambda t: versioned(t, 6), [], id="read-versioned-loads-a-good-file"),
])
def test_check(tmp_path, check, value):
    assert check(tmp_path) == value


def test_a_wrong_version_names_its_file(tmp_path):
    with pytest.raises(NamesError) as e:
        NAMES_DOC.check({"schemaVersion": 1}, tmp_path / "n.yaml")
    assert e.value.path == tmp_path / "n.yaml"


def yaml_at(tmp_path, text, *args):
    path = tmp_path / "f.yaml"
    path.write_text(text)
    return read_yaml(path, *args)


# id, the read (given tmp_path), the refusal: its type and line (its code first, {f} for the file)
@pytest.mark.parametrize("read, refusal", [
    pytest.param(lambda t: yaml_at(t, "a: 1\nb: [\n"), (InputError, r"^unreadable_yaml: {f}: .* at line 3 column 1$"),
                 id="bad-yaml-is-unreadable-yaml-at-its-line-and-column"),
    pytest.param(lambda t: yaml_at(t, "- a\n"), (InputError, r"^unreadable_yaml: {f}: a list, not a mapping$"), id="a-non-mapping-is-unreadable-yaml"),
    pytest.param(lambda t: parse_yaml("a: [", "x", "names_schema", error=NamesError), (NamesError, r"^names_schema: x: .* at line 1 column 5$"),
                 id="a-reader-names-its-own-code-and-error"),
])
def test_read_yaml_refused(tmp_path, read, refusal):
    with pytest.raises(refusal[0], match=refusal[1].replace("{f}", re.escape(str(tmp_path / "f.yaml")))) as e:
        read(tmp_path)
    assert code_of(e.value) == refusal[1].removeprefix("^").split(":")[0]


@pytest.mark.parametrize("read, value", [
    pytest.param(lambda t: yaml_at(t, "- a\n", list), ["a"], id="a-list-reads-when-asked-for"),
    pytest.param(lambda t: parse_yaml("", "x"), {}, id="empty-text-parses-to-a-mapping"),
])
def test_read_yaml(tmp_path, read, value):
    assert read(tmp_path) == value


def test_an_unreadable_yaml_error_names_its_file(tmp_path):
    with pytest.raises(InputError) as e:
        yaml_at(tmp_path, "a: [\n")
    assert e.value.path == str(tmp_path / "f.yaml")
