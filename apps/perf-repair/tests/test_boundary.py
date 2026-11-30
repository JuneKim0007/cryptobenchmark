"""One algorithm keeps one identity across results, compacted rows, device items and catalogs."""
from pathlib import Path

import pytest
import yaml
from cryptobench.shared.paths import GroupingTree, RunTree
from cryptobench.shared.catalogue.groups import group_catalog
from perfrepair.catalog.identity import UNSAFE, case_id_pattern, resolve
from cryptobench.shared.catalogue.names import Names
from cryptobench.shared.document.json_dump import write_json
from perfrepair.validation.boundary import boundary_violations
from perfrepair.validation.finding import ADVISORY, BLOCKING

NAMES = Names.load()
ROOT = Path(__file__).parents[3]
CASE_ID = "Cipher_AES-CBC-PKCS5Padding_ENCRYPT_AndroidOpenSSL_k128_i64_WARM_p16e64aab_fixed"
ROW = {"rowId": CASE_ID, "type": "Cipher", "algorithm": "AES/CBC/PKCS5Padding", "provider": "AndroidOpenSSL", "operation": "ENCRYPT",
       "keySize": 128, "inputSize": 64, "phase": "WARM", "variant": "fixed"}
ITEM = {"id": 1, "type": "Cipher", "name": "AES/CBC/PKCS5Padding", "provider": "AndroidOpenSSL", "family": "cipher.secret"}
VERDICT = {"status": "accepted", "canonical": "AES/CBC/PKCS5Padding"}


@pytest.fixture
def device(tmp_path):
    paths = GroupingTree(tmp_path)
    paths.root.mkdir()
    write_json(RunTree(tmp_path).rows, {"rows": [ROW]})
    write_json(RunTree(tmp_path).measurements, {"measurements": {CASE_ID: {}}})
    write_json(paths.items, {"items": [ITEM]})
    write_json(paths.screen, {"verdicts": {"1": VERDICT}})
    write_json(RunTree(tmp_path).used, {"items": [{"item": "Cipher|AES/CBC/PKCS5Padding|AndroidOpenSSL"}]})
    return tmp_path


def written(path_of, key, *docs):
    """An edit writing docs as the folder's file path_of names, under key."""
    def edit(device):
        write_json(path_of(device), {key: list(docs) if key != "measurements" else docs[0]})
    return edit


def rows(*docs):
    return written(lambda d: RunTree(d).rows, "rows", *docs)


def items(*docs):
    return written(lambda d: GroupingTree(d).items, "items", *docs)


def two_rows_in_one_cell(device):
    other = {**ROW, "rowId": CASE_ID.replace("p16e64aab", "p00000000")}
    rows(ROW, other)(device)
    write_json(RunTree(device).measurements, {"measurements": {CASE_ID: {}, other["rowId"]: {}}})


def catalog_gaps(device):
    items(ITEM, {**ITEM, "id": 2, "name": "FUTURE-KEM", "type": "KeyPairGenerator", "family": "keypairgen.none"},
          {**ITEM, "id": 3, "name": "AES/GCM/NoPadding"})(device)
    write_json(GroupingTree(device).screen, {"verdicts": {"1": VERDICT, "2": {"canonical": "FUTURE-KEM"}, "3": {"canonical": "AES/GCM/NoPadding"}}})
    write_json(RunTree(device).used, {"items": [{"item": "Cipher|AES/CBC/PKCS5Padding|AndroidOpenSSL"}, {"item": "Cipher|AES/GCM/NoPadding|AndroidOpenSSL"}]})


def nothing_yet(device):
    empty = device / "nothing-yet"
    empty.mkdir()
    return empty


# a row naming another provider or algorithm also names a case no item or measurement holds
ITEMLESS = {BLOCKING: ["case_id_reads_back", "measured_case_is_an_item"], ADVISORY: ["used_is_measured"]}


# id, the edit of the consistent device folder (it may return another folder) -> the invariants found, by severity
@pytest.mark.parametrize("edit, found", [
    pytest.param(lambda d: None, {}, id="a-consistent-run-has-no-finding"),
    pytest.param(nothing_yet, {}, id="a-folder-with-nothing-yet-has-no-finding"),
    *(pytest.param(rows({**ROW, **change}), found, id=f"an-id-that-differs-from-its-row-{next(iter(change))}-is-blocking")
      for change, found in (({"keySize": 256}, {BLOCKING: ["case_id_reads_back"]}), ({"provider": "BC"}, ITEMLESS),
                            ({"algorithm": "AES/GCM/NoPadding"}, ITEMLESS), ({"variant": "notFixed"}, {BLOCKING: ["case_id_reads_back"]}))),
    pytest.param(written(lambda d: RunTree(d).measurements, "measurements", {"other": {}}), {BLOCKING: ["ids_agree"]},
                 id="rows-and-measurements-holding-other-ids-are-blocking"),
    pytest.param(two_rows_in_one_cell, {BLOCKING: ["primitives_cell_is_one_row"]}, id="two-rows-in-one-table-cell-are-blocking"),
    pytest.param(items({**ITEM, "provider": "BC"}), {BLOCKING: ["measured_case_is_an_item", "used_is_an_item"]}, id="a-measured-case-with-no-item-is-blocking"),
    pytest.param(items(ITEM, {**ITEM, "id": 2, "name": "my cipher|v2"}), {BLOCKING: ["item_id_parses"]}, id="a-registered-name-holding-the-separator-is-blocking"),
    pytest.param(catalog_gaps, {ADVISORY: ["name_is_in_its_group", "names_agree", "used_is_measured"]}, id="catalog-gaps-are-advisory-and-a-used-item-with-no-measurement-is-reported"),
])
def test_boundary(device, edit, found):
    folder = edit(device) or device
    by = {}
    for v in boundary_violations(folder, NAMES):
        by.setdefault(v.severity, set()).add(v.invariant)
    assert {k: sorted(v) for k, v in by.items()} == found


def test_resolve_keeps_what_was_registered_and_joins_the_catalog():
    known = resolve("Cipher", "AES/CBC/PKCS5PADDING", "BC", "cipher.secret", NAMES)
    assert known.item == "Cipher|AES/CBC/PKCS5PADDING|BC"
    assert known.algorithm == "Cipher|AES/CBC/PKCS5Padding" and known.row == group_catalog().of("cipher.secret", "AES/CBC/PKCS5Padding").id
    unknown = resolve("Cipher", "my-cipher", "P", "unidentified", NAMES)
    assert (unknown.canonical, unknown.row, unknown.algorithm) == (None, None, "Cipher|my-cipher")


def test_a_name_listed_under_two_engine_types_has_two_algorithm_ids():
    mac, generator = (resolve(t, "HmacSHA1", "P", f, NAMES) for t, f in (("Mac", "mac.secret"), ("KeyGenerator", "keygen.none")))
    assert mac.algorithm != generator.algorithm


def test_a_case_id_written_by_the_harness_reads_back():
    assert case_id_pattern(ROW).match(CASE_ID)
    no_key = {"type": "MessageDigest", "algorithm": "SHA-512/256", "operation": "DIGEST", "provider": "BC", "inputSize": 64, "phase": "WARM", "variant": "fixed"}
    assert case_id_pattern(no_key).match("MessageDigest_SHA-512-256_DIGEST_BC_i64_WARM_fixed")


def test_no_two_catalog_names_share_a_case_id_part():
    for engine_type, spellings in NAMES.names.items():
        seen = {}
        for canonical in set(spellings.values()):
            assert seen.setdefault(UNSAFE.sub("-", canonical).lower(), canonical) == canonical, engine_type

