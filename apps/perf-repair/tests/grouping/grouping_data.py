import re

import yaml
from cryptobench.shared.document.json_dump import write_json
from helpers import CATALOG
from perfrepair.dto.screen import Verdict, screen_document
from perfrepair.run_dir import built
from testkit.flows.perf_repair.model import LIBRARY

from perfrepair.ai.parse.grouping_assign.kind import charter
from cryptobench.shared.catalogue.grouping import Family
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.names import Names
from perfrepair.data_handler.inbound.probe import Probe

FAMILIES = Families([
    Family("cipher.secret", "TypeC", "secret", "secret ciphers"),
    Family("cipher.pair", "TypeC", "pair", "pair ciphers"),
    Family("digest.none", "TypeD", "none", "digests"),
], Family("unidentified", "any", "unknown", "not identified"))


def service(type_, name, aliases=(), attributes=None):
    s = {"type": type_, "algorithm": name}
    if aliases:
        s["aliases"] = list(aliases)
    if attributes:
        s["attributes"] = attributes
    return s


PROBE = Probe({"providers": [
    {"name": "P1", "precedence": 1, "services": [
        service("TypeC", "ALG-S/M1"), service("TypeC", "ALG-P/X"), service("TypeD", "H1"),
        service("TypeC", "ALG-RAW", attributes={"SupportedKeyFormats": ["RAW"]}),
        service("KeyGenerator", "KS", aliases=["ks-alias"]), service("KeyPairGenerator", "KP")]},
    {"name": "P2", "precedence": 2, "services": [service("TypeC", "ALG-S/M1"), service("TypeC", "PASSWORD-ALG"),
                                                 service("TypeX", "OUT-OF-SCOPE")]},
]})
NAMES = PROBE.names(Names.load())
TRIAL = {"services": [
    {"provider": "P1", "type": "TypeC", "algorithm": "ALG-S/M1", "instantiates": True,
     "defaultRun": {"works": True, "keyAlgorithm": "KS", "keyProvider": "P1", "keySize": 128, "providerChose": "M1 iv=16B"}},
    {"provider": "P2", "type": "TypeC", "algorithm": "ALG-S/M1", "instantiates": True,
     "defaultRun": {"works": True, "keyAlgorithm": "ks-alias", "keyProvider": "P1", "keySize": 128}},
    {"provider": "P1", "type": "TypeC", "algorithm": "ALG-P/X", "instantiates": True,
     "defaultRun": {"works": True, "keyAlgorithm": "KP", "keySize": 2048}},
    {"provider": "P1", "type": "TypeC", "algorithm": "ALG-RAW", "instantiates": True,
     "defaultRun": {"works": False, "error": "SomeException: no key"}},
    {"provider": "P2", "type": "TypeC", "algorithm": "PASSWORD-ALG", "instantiates": True,
     "defaultRun": {"works": False, "error": "NoSuchAlgorithmException: no provider generates PASSWORD-ALG"}},
    {"provider": "P1", "type": "TypeD", "algorithm": "H1", "instantiates": True, "defaultRun": {"works": True}},
    {"provider": "P2", "type": "TypeX", "algorithm": "OUT-OF-SCOPE", "instantiates": True},
]}
INVENTORY = {"providers": {"P2": {"TypeC": {"PASSWORD-ALG": {"runs": False, "reason": "no provider generates PASSWORD-ALG"}}}}}
PREPARED = {"cases": [
    {"id": "c1", "provider": "P1", "type": "TypeC", "algorithm": "ALG-S/M1", "keySize": 128, "key": {"kind": "secret"}},
    {"id": "c2", "provider": "P1", "type": "TypeC", "algorithm": "ALG-S/M1", "keySize": 256, "key": {"kind": "secret"}},
]}
BENCHMARK = {"cases": [{"id": "c1", "provider": "P1", "type": "TypeC", "algorithm": "ALG-S/M1"}]}


CHARTER = charter(LIBRARY)


def item_name(task):
    return yaml.safe_load(task.text)["item"]["name"]


def by_name(task, *_):
    name, message = item_name(task), yaml.safe_load(task.text)
    for group in message["groups"]:
        if any(m.startswith(f"{name} @") for m in group["members"]):
            return {"group": group["id"], "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "same"}
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return {"group": "", "newGroup": {"id": slug, "description": f"the function {name}"}, "amend": [], "reason": "new"}


BROKEN = {3: "ALG-S/M1", 4: "ALG-S/M1", 6: "H1"}


def screen(paths, broken=BROKEN):
    verdicts = {n: Verdict("broken", "r", "s", broken[n]) if n in broken else Verdict("accepted", "r", "s", f"A{n}")
                for n in range(1, 7)}
    write_json(paths.screen, screen_document(verdicts, CATALOG, built(paths)))
