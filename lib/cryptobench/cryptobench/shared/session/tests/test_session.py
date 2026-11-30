"""session.yaml: what parse reads or refuses, and how resolve turns it and adb's rows into targets, skips, notices and ordered groups."""
import pytest

from cryptobench.shared.device.probe import DeviceRow
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.session import document, targets
from testkit.files import tree

PIXEL = DeviceRow("56301AAAA00001", "56301AAAA00001", "device", "physical", "Pixel 10", 37, "usb")
EMU = DeviceRow("emulator:cb-api33", "emulator-5554", "device", "emulator", "sdk", 33, "emulator")
SAMSUNG = DeviceRow("R58N00000001", "R58N00000001", "unauthorized", connection="usb",
                    reason="device_unauthorized: R58N00000001 is unauthorized; unlock the device and accept its USB debugging prompt")
OLD = DeviceRow("HT0000000002", "HT0000000002", "device", "physical", "Old", 26, "usb", note="unstable_id: HT0000000002: ro.serialno is unknown")
TV = DeviceRow("TV0000000003", "TV0000000003", "device", "physical", "Box", 30, "usb", form="tv")
ROWS = [PIXEL, EMU, SAMSUNG, OLD]
SUITE = "defaults: {suites: [tier1.yaml]}\n"
LISTED = "devices: {select: listed}\n"
HOST = "host: {benchmark: true}\n"
FILES = "schemaVersion: 1\n"


@pytest.fixture
def folder(tmp_path):
    tree(tmp_path, {"global.yaml": FILES, "host.yaml": FILES, "tier1.yaml": FILES, "tier2.yaml": FILES, "other": {"tier1.yaml": FILES}})
    return tmp_path


def session(folder, text):
    path = folder / "session.yaml"
    path.write_text("schemaVersion: 1\n" + text)
    return document.parse(path)


@pytest.mark.parametrize("text, expected", [
    ("devices: {select: some}\n", "wrong_type"), ("devices: {emulators: 'yes'}\n", "wrong_type"), ("devices: {probe: true}\n", "unknown_keys"),
    ("targets: [a]\n", "not_a_mapping"), ("targets: {a: {suite: [x]}}\n", "unknown_keys"), ("defaults: {suites: tier1.yaml}\n", "wrong_type"),
    ("defaults: {config: 3}\n", "wrong_type"), ("name: 'a/b'\n", "wrong_type"), ("extra: 1\n", "unknown_keys"),
    (None, "^missing_file: .*absent.yaml \\(session\\)$"),
    ("", {"name": "session"}), ("name: tiers\n", {"name": "tiers"}),
    ("discovery: verify\nprobeStore: store\n", {"discovery": "verify", "probe_store": "store"}),
    ("name: x\n", {"discovery": None, "probe_store": None}),
    ("discovery: fresh\n", "^wrong_type: .*: discovery is 'fresh'; expected one of overwrite, keep, reuse, verify$"),
    ("discovery: verify\n", "^missing_field: .*: probeStore; discovery verify checks the stored probe of this build$"),
    ("discovery: keep\nprobeStore: store\n", "^wrong_type: .*: probeStore is set with discovery 'keep'; it is read only by discovery verify$"),
    ("probeStore: store\n", "^wrong_type: .*: probeStore is set with discovery None; it is read only by discovery verify$"),
    ("discovery: verify\nprobeStore: [a]\n", "^wrong_type: .*: probeStore is \\['a'\\]; expected a folder path$"),
], ids=["select-unknown", "emulators-not-bool", "devices-unknown-key", "targets-not-mapping", "target-unknown-key", "suites-not-list",
        "config-not-path", "name-with-slash", "unknown-top-key", "missing-file", "name-is-the-stem", "name-given", "discovery-read",
        "discovery-unset", "discovery-unknown", "verify-without-store", "store-with-keep", "store-without-discovery", "store-not-a-path"])
def test_parse(text, expected, folder):
    read = (lambda: session(folder, text)) if text is not None else (lambda: document.parse(folder / "absent.yaml"))
    if isinstance(expected, str):
        with pytest.raises(InputError, match=expected if expected.startswith("^") else None) as refused:
            read()
        assert expected.startswith("^") or refused.value.code == expected
    else:
        parsed = read()
        for field, value in expected.items():
            assert getattr(parsed, field) == (folder / value if field == "probe_store" and value else value)


def bad_target(target, line):
    return pytest.param(f"{LISTED}{SUITE}targets:\n  {target}\n  HT0000000002: {{}}\n", ROWS, {},
                        {"skipped_start": [(target.split(":")[0], line)], "names": ["HT0000000002"]}, id="bad-target " + target)


DISCOVERY = f"{LISTED}{HOST}{SUITE}targets: {{56301AAAA00001: {{}}}}\n"
HOST_LAST = f"{HOST}defaults: {{suites: [tier1.yaml], order: 0}}\ntargets:\n  56301AAAA00001: {{order: 2}}\n  host: {{config: host.yaml}}\n"


@pytest.mark.parametrize("text, rows, aliases, expected", [
    pytest.param(SUITE, ROWS, {}, {"names": ["56301AAAA00001", "HT0000000002"], "fields": {
        "56301AAAA00001": {"key": "56301AAAA00001", "transport": "56301AAAA00001", "order": 0, "config": "global.yaml"},
        "HT0000000002": {"key": "HT0000000002", "transport": "HT0000000002", "order": 0}},
        "notices": ["host_benchmark_not_set: host.benchmark is false"]}, id="select-all-ready-physical-with-defaults"),
    pytest.param("devices: {emulators: true}\n" + SUITE, ROWS, {}, {"names": ["56301AAAA00001", "emulator:cb-api33", "HT0000000002"]},
                 id="emulators-only-when-asked"),
    pytest.param(f"{LISTED}{SUITE}targets:\n  pixel10: {{}}\n  emulator-5554: {{order: 1}}\n", ROWS, {"pixel10": "56301AAAA00001"},
                 {"names": ["pixel10", "emulator-5554"], "fields": {"pixel10": {"key": "56301AAAA00001", "order": 0},
                                                                    "emulator-5554": {"key": "emulator:cb-api33", "order": 1}}},
                 id="listed-by-alias-or-serial"),
    bad_target("nosuch: {}", "device_not_attached: nosuch: adb lists no such key, alias or serial; attached: "),
    bad_target("R58N00000001: {}", "device_unauthorized: R58N00000001 is unauthorized"),
    bad_target("56301AAAA00001: {order: -1}", "invalid_order: 56301AAAA00001: -1; use an integer >= 0"),
    bad_target("56301AAAA00001: {order: 1.5}", "invalid_order: 56301AAAA00001: 1.5"),
    bad_target("56301AAAA00001: {order: 'two'}", "invalid_order: 56301AAAA00001: 'two'"),
    bad_target("56301AAAA00001: {order: true}", "invalid_order: 56301AAAA00001: True"),
    bad_target("56301AAAA00001: {config: missing.yaml}", "missing_file: "),
    bad_target("56301AAAA00001: {suites: []}", "nothing_to_measure: 56301AAAA00001: no suites"),
    bad_target("56301AAAA00001: {suites: [absent.yaml]}", "missing_file: "),
    bad_target("56301AAAA00001: {suites: [tier1.yaml, other/tier1.yaml]}", "target_conflict: 56301AAAA00001: suites "),
    pytest.param(f"defaults: {{config: absent.yaml, suites: [tier1.yaml]}}\n{LISTED}targets: {{HT0000000002: {{}}}}\n", ROWS, {},
                 {"skipped": [("HT0000000002", "missing_file: {folder}/absent.yaml (defaults.config)")]}, id="named-config-never-falls-back"),
    pytest.param(f"{SUITE}targets:\n  pixel10: {{}}\n  56301AAAA00001: {{}}\n", ROWS, {"pixel10": "56301AAAA00001"},
                 {"skipped": [("56301AAAA00001", "target_conflict: pixel10 and 56301AAAA00001 name one device, 56301AAAA00001"),
                              ("pixel10", "target_conflict: pixel10 and 56301AAAA00001 name one device, 56301AAAA00001")]},
                 id="two-names-one-device-skip-both"),
    pytest.param(HOST_LAST, ROWS, {}, {"fields": {"host": {"order": 3, "transport": None, "config": "host.yaml"}}}, id="host-after-last-group"),
    pytest.param(HOST_LAST.replace("{config: host.yaml}", "{config: host.yaml, order: 0}"), ROWS, {}, {"fields": {"host": {"order": 0}}},
                 id="host-order-set"),
    pytest.param(HOST + SUITE, [], {}, {"fields": {"host": {"order": 0}}}, id="host-without-phones"),
    pytest.param(SUITE + "targets: {host: {}}\n", [], {}, {"skipped": [("host", "host_benchmark_not_set: host.benchmark is false")],
                 "nothing": "nothing_to_measure: no device target is ready or resolved; host.benchmark is false"}, id="listed-host-without-benchmark"),
    pytest.param(f"devices: {{emulators: true}}\n{HOST}{SUITE}targets:\n  emulator:cb-api33: {{order: 1}}\n", ROWS, {},
                 {"groups": [["56301AAAA00001", "HT0000000002"], ["emulator:cb-api33"], ["host"]]}, id="groups-ascending"),
    pytest.param("discovery: verify\nprobeStore: store\n" + DISCOVERY, ROWS, {}, {"names": ["56301AAAA00001"], "skipped": [
        ("host", "discovery_not_applicable: host: discovery verify: verify checks a device's stored probe")]}, id="discovery-verify-skips-host"),
    pytest.param("discovery: reuse\n" + DISCOVERY, ROWS, {}, {"names": ["host"], "skipped": [
        ("56301AAAA00001", "discovery_not_applicable: 56301AAAA00001: discovery reuse: a device run probes the device it measures")]},
                 id="discovery-reuse-skips-device"),
    pytest.param(f"discovery: reuse\n{LISTED}{HOST}defaults: {{suites: [absent.yaml]}}\ntargets: {{56301AAAA00001: {{order: -1}}, host: {{order: -1}}}}\n",
                 ROWS, {}, {"skipped": [
                     ("56301AAAA00001", "discovery_not_applicable: 56301AAAA00001: discovery reuse: a device run probes the device it measures"),
                     ("host", "invalid_order: host: -1; use an integer >= 0")]}, id="discovery-refusal-before-order-and-files"),
    pytest.param(SUITE + HOST, [TV, EMU], {}, {"names": ["TV0000000003", "host"], "fields": {"TV0000000003": {"form": "tv"}, "host": {"form": None}}},
                 id="form-is-a-label"),
    pytest.param("devices: {emulators: true}\n" + HOST + SUITE, ROWS, {}, {"fields": {
        "56301AAAA00001": {"kind": "physical"}, "emulator:cb-api33": {"kind": "emulator"}, "HT0000000002": {"kind": "physical"}, "host": {"kind": "host"}}},
                 id="kind-carried-host-is-host"),
])
def test_resolve(text, rows, aliases, expected, folder):
    result = targets.resolve(session(folder, text), rows, aliases, lambda: folder / "global.yaml")
    named = {t.name: t for t in result.targets}
    assert "names" not in expected or [t.name for t in result.targets] == expected["names"]
    for name, fields in expected.get("fields", {}).items():
        for field, value in fields.items():
            assert getattr(named[name], field) == (folder / value if field == "config" else value), (name, field)
    skipped = [(name, line.format(folder=folder)) for name, line in expected.get("skipped", [])]
    assert "skipped" not in expected or sorted(result.skipped) == sorted(skipped)
    for (name, line), (found, why) in zip(expected.get("skipped_start", []), result.skipped):
        assert len(result.skipped) == 1 and found == name and why.startswith(line), why
    assert "notices" not in expected or result.notices == expected["notices"]
    assert "groups" not in expected or [[t.name for t in g] for g in targets.groups(result.targets)] == expected["groups"]
    assert "nothing" not in expected or str(targets.nothing_to_measure(result)).startswith(expected["nothing"])
