import json
from pathlib import Path

import pytest
import yaml
from helpers import CATALOG as SCREEN_CATALOG, QUIET
from testkit.flows.perf_repair.model import LIBRARY

from cryptobench.shared.paths import GroupingTree
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from perfrepair.ai.runtime.agent import ScriptedConversations
from perfrepair.ai.runtime.engine.decide import decide
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.interchange import CATALOG as INTERCHANGE
from cryptobench.shared.catalogue.interchange import interchange, load
from cryptobench.shared.catalogue.names import CATALOG, Names
from perfrepair.catalog.screening import Screening
from perfrepair.catalog.signature import signature
from perfrepair.data_handler.inbound.probe import Probe
from cryptobench.shared.catalogue.grouping import (
    KEY_APP_HELD,
    KEY_PROVIDER_HELD,
    KEY_UNKNOWN,
    Item,
    Profile,
    items_document,
    profiles_document,
)
from perfrepair.dto.grouping_state import Group, code_made
from perfrepair.dto.screen import Verdict, screen_document
from cryptobench.shared.catalogue.signature import (
    CONVENTION,
    EXPORTABLE,
    KEY_MATERIAL,
    NON_EXPORTABLE,
    UNKNOWN,
)
from perfrepair.files import read_document
from cryptobench.shared.document.json_dump import write_json
from perfrepair.grouping.build.items import build
from perfrepair.grouping.report.checks import report
from perfrepair.probe.identified import identified, screened_out
from perfrepair.run_dir import built
from perfrepair.screen.groups import code_group_id, code_groups
from perfrepair.screen.handler import ScreeningHandler
from perfrepair.validation.grouping.output import validate_output
from perfrepair.validation.parse.grouping_assign import (
    MAX_DESCRIPTION,
    _signature_problems,
)

NAMES, FAMILIES = Names.load(), Families.load()
SCREENING = Screening.load(names=NAMES)
RUNTIMES = Path(__file__).parents[1] / "fixtures" / "runtimes"
RAW = {"SupportedKeyFormats": ["RAW"]}
HANDLE = {"SupportedKeyClasses": ["vendor.store.HandleKey"]}

# items not screened out, and those asked: every name groups.yaml does not list; a catalog change that moves these is deliberate:
# android36: six OAEP names on two providers (what MGF1 they resolve varies); each JDK: RSASSA-PSS (parameters set at init)
ASKED = {"jdk17": (137, 1), "jdk21": (144, 1), "jdk25": (158, 1), "android36": (105, 12)}


def sig(engine_type, name, resolved=None, contract=KEY_APP_HELD):
    return signature(engine_type, name, resolved, contract, NAMES)


def facts(s, *keys):
    """What a row reads of a signature: decided, assumed, known, components (their names), known.<c>, status.<c> or value.<c>."""
    by_name = {c.name: c for c in s.components}
    read = {"decided": lambda: s.decided, "assumed": lambda: s.assumed, "known": s.known, "components": lambda: sorted(by_name)}
    out = {}
    for key in keys:
        kind, _, component = key.partition(".")
        out[key] = (read[kind]() if not component else s.known().get(component) if kind == "known"
                    else getattr(by_name[component], "status" if kind == "status" else "value"))
    return out


MADE = signature("KeyGenerator", "AES", None, KEY_UNKNOWN, NAMES, key_material=EXPORTABLE)
UNRECORDED = signature("KeyGenerator", "AES", None, KEY_UNKNOWN, NAMES)
HELD = signature("KeyGenerator", "AES", None, KEY_UNKNOWN, NAMES, key_material=NON_EXPORTABLE)
CONFLICTED = Probe({"providers": [
    {"name": "P", "services": [{"type": "Mac", "algorithm": "HmacSHA256", "aliases": ["FOOMAC", "PBEWITHHMACSHA256"]}]},
    {"name": "Q", "services": [{"type": "Mac", "algorithm": "HmacSHA512", "aliases": ["FOOMAC"]}]}]}).names(NAMES)
GCM_128 = sig("Cipher", "AES_128/GCM/NoPadding", "ivBytes=12 tagBits=128")

# id, two signatures -> the components a's differs from b's in, and how many distinct (signatures, identities) they are
SPLITS = [
    ("key-size-iv-and-tag-do-not-split", GCM_128, sig("Cipher", "AES/GCM/NoPadding", "GCM iv=12B"), [], (1, 1)),
    ("a-key-size-and-case-do-not-split", GCM_128, sig("Cipher", "aes_256/gcm/nopadding"), [], (1, 1)),
    ("mode-splits", GCM_128, sig("Cipher", "AES/CBC/NoPadding"), ["mode"], (2, 2)),
    ("pkcs7-is-pkcs5", sig("Cipher", "AES/CBC/PKCS7Padding"), sig("Cipher", "AES/CBC/PKCS5Padding"), [], (1, 1)),
    ("oaep-resolved-decides-across-spellings", sig("Cipher", "RSA/ECB/OAEPPadding", "digest=SHA-1 mgf1=SHA-1 labelBytes=0"),
     sig("Cipher", "RSA/ECB/OAEPWithSHA-1AndMGF1Padding", "OAEP digest=SHA1 mgf1=SHA-1"), [], (1, 1)),
    ("oaep-resolved-splits-mgf1", sig("Cipher", "RSA/ECB/OAEPWithSHA-256AndMGF1Padding", "digest=SHA-256 mgf1=SHA-1"),
     sig("Cipher", "RSA/ECB/OAEPWithSHA-256AndMGF1Padding", "digest=SHA-256 mgf1=SHA-256"), ["mgf1"], (2, 2)),
    ("signature-encoding-splits", sig("Signature", "SHA256withECDSA"), sig("Signature", "SHA256withECDSAinP1363Format"), ["encoding"], (2, 2)),
    ("signature-digest-splits", sig("Signature", "NONEwithECDSA"), sig("Signature", "SHA256withECDSA"), ["digest", "prehashed"], (2, 2)),
    ("signature-curve-splits", sig("Signature", "Ed25519"), sig("Signature", "Ed448"), ["curve"], (2, 2)),
    ("signature-scheme-splits", sig("Signature", "SHA256withRSA"), sig("Signature", "SHA256withRSA/PSS"), ["scheme"], (2, 2)),
    ("password-based-splits-from-raw", sig("Mac", "PBEWithHmacSHA256"), sig("Mac", "HmacSHA256"), ["passwordBased"], (2, 2)),
    ("one-pbe-mac-in-two-spellings", sig("Mac", "PBEWITHHMACSHA"), sig("Mac", "PBEWithHmacSHA1"), [], (1, 1)),
    ("pkcs12-splits-from-the-other-kdf", sig("Mac", "HmacPBESHA256"), sig("Mac", "PBEWithHmacSHA256"), [], (2, 2)),
    ("a-derived-key-length-the-pbe-name-fixes-splits", sig("Cipher", "PBEWITHMD5AND128BITAES-CBC-OPENSSL"),
     sig("Cipher", "PBEWITHMD5AND256BITAES-CBC-OPENSSL"), ["derivedBits"], (2, 2)),
    ("an-aes-key-length-the-pbe-name-fixes-splits", sig("Cipher", "PBEWithHmacSHA256AndAES_128"), sig("Cipher", "PBEWithHmacSHA256AndAES_256"),
     ["derivedBits"], (2, 2)),
    ("a-call-key-size-does-not-split", sig("Cipher", "AES_128/GCM/NoPadding"), sig("Cipher", "AES_256/GCM/NoPadding"), [], (1, 1)),
    ("an-assumed-key-has-the-app-held-identity", sig("Mac", "HmacSHA256", contract=KEY_UNKNOWN), sig("Mac", "HmacSHA256"), [], (2, 1)),
    ("an-unrecorded-key-material-never-joins-a-recorded-one", UNRECORDED, MADE, [KEY_MATERIAL], (2, 2)),
    ("a-recorded-key-material-never-joins-an-unrecorded-one", MADE, UNRECORDED, [KEY_MATERIAL], (2, 2)),
    ("two-unrecorded-key-materials-may-join", UNRECORDED, UNRECORDED, [], (1, 1)),
    ("an-exportable-key-never-joins-a-held-one", MADE, HELD, [KEY_MATERIAL], (2, 2)),
    ("the-catalog-s-name-wins-over-an-alias", signature("Mac", "PBEWITHHMACSHA256", None, KEY_APP_HELD, CONFLICTED),
     sig("Mac", "PBEWithHmacSHA256"), [], (1, 1)),
]


@pytest.mark.parametrize("a, b, differing, distinct", [pytest.param(*row[1:], id=row[0]) for row in SPLITS])
def test_split(a, b, differing, distinct):
    assert (a.differing(b), (1 if a == b else 2, len({a.identity, b.identity}))) == (differing, distinct)


# id, a signature -> what the row reads of it
FACTS = [
    ("gcm-is-decided-and-knows-its-mode", GCM_128, {"decided": True, "known.mode": "GCM"}),
    ("oaep-is-known-only-from-resolved-never-the-name-s-default", sig("Cipher", "RSA/ECB/OAEPWithSHA-256AndMGF1Padding", contract=KEY_PROVIDER_HELD),
     {"decided": False, "status.mgf1": UNKNOWN, "known.digest": "SHA-256"}),
    ("a-bare-oaep-knows-no-digest-or-mgf1", sig("Cipher", "RSA/ECB/OAEPPadding"), {"status.digest": UNKNOWN, "status.mgf1": UNKNOWN}),
    ("a-bare-name-has-no-mode-or-padding-it-could-default-to", sig("Cipher", "AES"),
     {"status.mode": UNKNOWN, "status.padding": UNKNOWN, "known.base": "AES"}),
    ("a-pbe-name-s-kdf-is-convention", sig("Cipher", "PBEWithHmacSHA256AndAES_128"), {"status.kdf": CONVENTION}),
    ("a-missing-key-contract-is-assumed-where-the-comparison-supports-it", sig("Mac", "HmacSHA256", contract=KEY_UNKNOWN),
     {"decided": True, "assumed": ("key",), "identity": sig("Mac", "HmacSHA256").identity}),
    ("a-generator-s-missing-key-contract-is-asked-for", sig("KeyGenerator", "AES", contract=KEY_UNKNOWN), {"decided": False}),
    ("a-generator-assumes-its-consumer", sig("KeyGenerator", "AES"), {"decided": True, "assumed": ("consumer",)}),
    ("a-digest-has-no-key-or-key-material", sig("MessageDigest", "SHA-256"), {"components": ["function"]}),
    ("a-mac-has-no-key-material", sig("Mac", "HmacSHA256"), {"components": ["construction", "digest", "key", "passwordBased"]}),
    ("key-material-comes-from-the-trial", MADE, {f"value.{KEY_MATERIAL}": EXPORTABLE}),
    ("else-from-a-provider-held-contract", sig("KeyGenerator", "AES", contract=KEY_PROVIDER_HELD), {f"value.{KEY_MATERIAL}": NON_EXPORTABLE}),
    ("else-from-an-app-held-contract", sig("KeyGenerator", "AES"), {f"value.{KEY_MATERIAL}": EXPORTABLE}),
    ("else-it-is-unknown", sig("KeyGenerator", "AES", contract=KEY_UNKNOWN), {f"status.{KEY_MATERIAL}": UNKNOWN}),
    ("an-unknown-name-is-unknown", sig("Mac", "NOT-CATALOGUED"), {"known": {"key": KEY_APP_HELD}, "decided": False}),
    ("an-uncatalogued-conflict-is-unknown", signature("Mac", "FOOMAC", None, KEY_APP_HELD, CONFLICTED), {"decided": False}),
]


@pytest.mark.parametrize("s, wanted", [pytest.param(*row[1:], id=row[0]) for row in FACTS])
def test_facts(s, wanted):
    got = facts(s, *(k for k in wanted if k != "identity"))
    if "identity" in wanted:
        got["identity"] = s.identity
    assert got == wanted


def test_every_catalogued_name_of_a_family_engine_has_a_rule_or_is_listed_as_having_none():
    # the regex rules stop at the names master listed: the signature goes in phase 6; until then a newer name is listed, and its facts are its entry
    from cryptobench.shared.catalogue.groups import group_catalog
    unruled = json.loads((Path(__file__).parents[1] / "fixtures" / "signature-unruled.json").read_text())
    families, engines, missing = Families.load(), interchange().engines, []
    for group in group_catalog().families:
        engine_type = families.by_id[group.family].type
        missing += [f"{engine_type}|{n}" for n in group.algorithms if not (engine_type in engines and engines[engine_type].rule_of(n))]
    assert sorted(missing) == unruled


def test_a_rule_naming_a_component_outside_its_splits_is_refused(tmp_path):
    doc = yaml.safe_load(INTERCHANGE.read_text())
    doc["engines"]["Mac"]["splits"].remove("kdf")
    path = tmp_path / "interchange.yaml"
    path.write_text(yaml.safe_dump(doc))
    with pytest.raises(ValueError, match="interchange_component"):
        load(path)


def runtime(name):
    probe = Probe(read_document(RUNTIMES / name / "probe.yaml"))
    names = probe.names(NAMES)
    items, profiles = build(probe, names, read_document(RUNTIMES / name / "trial.yaml"), FAMILIES)
    handler = ScreeningHandler(SCREENING, names)
    return items, profiles, {i.id: handler.verdict(i.type, i.name) for i in items}


@pytest.mark.parametrize("name", sorted(ASKED))
def test_each_runtime_asks_what_the_catalog_leaves_open(name):
    items, _, verdicts = runtime(name)
    before = [i for i in items if not screened_out(verdicts[i.id])]
    after = [i for i in items if not identified(i, verdicts)]
    assert (len(before), len(after)) == ASKED[name]


@pytest.mark.parametrize("name", sorted(ASKED))
def test_each_runtimes_code_groups_place_each_coded_item_once_and_stay_within_a_description(name):
    items, profiles, verdicts = runtime(name)
    groups = code_groups(items, verdicts, profiles)
    placed = [m for g in groups.values() for m in g.members]
    assert (sorted(placed), [gid for gid, g in groups.items() if len(g.description) > MAX_DESCRIPTION],
            [gid for gid, g in groups.items() if len({profiles[m].signature.identity for m in g.members if not screened_out(verdicts[m])}) > 1]) == (
        [i.id for i in items if identified(i, verdicts)], [], [])


def service(engine_type, name, attributes=None):
    return {"type": engine_type, "algorithm": name, "attributes": attributes or {}}


PROBE = Probe({"providers": [
    {"name": "P1", "services": [service("Mac", "HmacSHA256", RAW), service("Cipher", "RSA/ECB/OAEPPadding", RAW),
                                service("KeyGenerator", "AES"), service("Signature", "SHA256withRSA/PSS", RAW)]},
    {"name": "P2", "services": [service("Mac", "HMACSHA256"), service("Cipher", "RSA/ECB/OAEPPadding", HANDLE),
                                service("KeyGenerator", "AES"), service("Signature", "SHA256withRSA/PSS", RAW)]},
    {"name": "P3", "services": [service("Mac", "HmacSHA256", HANDLE), service("Cipher", "RSA/ECB/OAEPWithSHA-1AndMGF1Padding", RAW)]},
]})
RESOLVED = {("P1", "RSA/ECB/OAEPPadding"): "digest=SHA-1 mgf1=SHA-1", ("P3", "RSA/ECB/OAEPWithSHA-1AndMGF1Padding"): "digest=SHA-1 mgf1=SHA-1"}
# P1's generator made a RAW key it encodes: application-held; P2's recorded neither, so it is unknown and alone
MADE = {"P1": {"keyMaterial": "exportable", "keyFormat": "RAW"}}
TRIAL = {"services": [{"provider": p["name"], "type": s["type"], "algorithm": s["algorithm"], "instantiates": True,
                       "defaultRun": {"works": True, "providerChose": RESOLVED.get((p["name"], s["algorithm"])),
                                      **(MADE.get(p["name"], {}) if s["type"] == "KeyGenerator" else {})}}
                      for p in PROBE._document["providers"] for s in p["services"]]}


@pytest.fixture
def chain(tmp_path):
    paths = GroupingTree(tmp_path)
    paths.root.mkdir()
    names = PROBE.names(NAMES)
    items, profiles = build(PROBE, names, TRIAL, FAMILIES)
    write_json(paths.items, items_document(items))
    write_json(paths.profiles, profiles_document(profiles))
    handler = ScreeningHandler(SCREENING, names)
    write_json(paths.screen, screen_document({i.id: handler.verdict(i.type, i.name) for i in items},
                                             SCREEN_CATALOG, built(paths)))
    return paths


def answer_new(task, *_):
    return {"group": "", "newGroup": {"id": f"g-{abs(hash(task.item)) % 10**8}", "description": "d"}, "amend": [], "reason": "r"}


def run(paths, answers=answer_new):
    kind = GroupingKind(paths, FAMILIES)
    agent = ScriptedConversations(answers)
    return decide(kind, charter(LIBRARY), agent, paths.root, **QUIET), agent, kind


def members(knowledge, kind, gid_filter=code_made):
    return sorted(sorted(kind.by_id[m].qualified for m in g.members) for gid, g in knowledge.groups.items() if gid_filter(gid))


def test_report_accepts_signature_groups_and_marks_what_convention_assumed(chain):
    run(chain)
    document = report(chain, FAMILIES)
    kind = GroupingKind(chain, FAMILIES)
    assert validate_output(document, kind.by_id, kind.screen, kind.profiles) == []
    findings = [f for f in read_document(chain.checks)["findings"] if f["kind"] == "convention_assumed"]
    assert {kind.by_id[f["items"][0]].type: (f["severity"], f["detail"]) for f in findings} == {
        "Mac": ("warning", "grouped by provider convention, not recorded data: key"),
        "Signature": ("warning", "grouped by provider convention, not recorded data: mgf1, salt")}


def test_a_join_across_a_known_component_is_refused_and_an_unknown_generator_joins_nothing(chain):
    kind = GroupingKind(chain, FAMILIES)
    knowledge = kind.empty()
    p1 = next(i for i in kind.items() if i.qualified == "Cipher|RSA/ECB/OAEPPadding|P2")
    target = next(i for i in kind.items() if i.qualified == "KeyGenerator|AES|P1")
    knowledge.groups["other"] = Group(p1.family, "d", [next(i.id for i in kind.items() if i.qualified == "Cipher|RSA/ECB/OAEPPadding|P1")])
    join = '{"group": "other", "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "r"}'
    _, problems = kind.check(p1, join, knowledge)
    assert any("key=app_held" in p and "key=provider_held" in p for p in problems)
    knowledge.groups["gen"] = Group(target.family, "d", [next(i.id for i in kind.items() if i.qualified == "KeyGenerator|AES|P2")])
    join = '{"group": "gen", "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "r"}'
    assert any("joins no group" in p for p in kind.check(target, join, knowledge)[1])


def test_gate_c_splits_a_generator_that_ran_from_one_that_did_not_as_on_the_recorded_device():
    service = lambda provider, run: {"provider": provider, "type": "KeyGenerator", "algorithm": "AES", "instantiates": True, "defaultRun": run}
    trial = {"services": [service("P1", {"works": False, "error": "IllegalStateException: Not initialized"}),
                          service("P2", {"works": True, "keySize": 128, "keyMaterial": EXPORTABLE})]}
    probe = Probe({"providers": [{"name": p, "services": [{"type": "KeyGenerator", "algorithm": "AES"}]} for p in ("P1", "P2")]})
    items, profiles = build(probe, probe.names(NAMES), trial, FAMILIES)
    by_provider = {i.provider: i for i in items}
    assert profiles[by_provider["P2"].id].signature.known()[KEY_MATERIAL] == EXPORTABLE
    group = Group("f", "d", [by_provider["P2"].id])
    problems = _signature_problems("g", by_provider["P1"], {"g": group}, profiles)
    assert len(problems) == 1 and "keyMaterial=exportable" in problems[0] and "this item has keyMaterial=unknown" in problems[0]


def test_a_screened_out_generator_keeps_key_materials_apart_and_other_groups_keep_their_id():
    made, unrecorded = (signature("KeyGenerator", "AES", None, KEY_UNKNOWN, NAMES, key_material=EXPORTABLE),
                        signature("KeyGenerator", "AES", None, KEY_UNKNOWN, NAMES))
    item, verdict = Item(1, "KeyGenerator", "AES", "P1", "f"), Verdict("broken", "r", canonical="AES")
    ids = [code_group_id(item, verdict, Profile(signature=s, keyKind="none", keyKindFrom="x", instantiates=True, runs=True))
           for s in (made, unrecorded, made)]
    assert ids[0] == ids[2] != ids[1]
    mac = Profile(signature=sig("Mac", "HmacSHA256"), keyKind="none", keyKindFrom="x", instantiates=True, runs=True)
    assert code_group_id(item, verdict, mac) == code_group_id(item, verdict)
