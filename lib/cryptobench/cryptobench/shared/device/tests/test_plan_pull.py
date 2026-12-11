"""The plan pull, preparation/'s one writer: a stopped process's partial plan never replaces a held one; a read for the device's state
never reaches preparation/."""
import pytest
import yaml

from cryptobench.shared.device.plan import device_plan, pull_plan, recorded_skips
from testkit.fakes.device import Phone, listed_entry

HELD = "cases: [{id: kept}]\n"


def pulled(device, preparation):
    pull_plan(device, preparation)


def stopped(device, preparation):
    pull_plan(device, preparation, partial=True)


def read(device, _preparation):
    device_plan(device), recorded_skips(device)


# (the pull, preparation/ holds a plan) -> preparation/'s prepared.yaml after it: the device's, the held one, or none
PULLS = [
    ("a-process-s-plan-replaces-a-held-one", pulled, True, "device"),
    ("a-process-s-plan-fills-an-empty-folder", pulled, False, "device"),
    ("a-stopped-process-keeps-a-held-plan", stopped, True, "held"),
    ("a-stopped-process-fills-an-empty-folder", stopped, False, "device"),
    ("a-read-keeps-a-held-plan", read, True, "held"),
    ("a-read-writes-no-plan", read, False, None),
]


@pytest.mark.parametrize("pull, there, after", [row[1:] for row in PULLS], ids=[row[0] for row in PULLS])
def test_the_plan_pull_writes_preparation_by_its_rule(tmp_path, pull, there, after):
    device, preparation = Phone(tmp_path), tmp_path / "preparation"
    device.plan = {"a": listed_entry("a")}
    if there:
        preparation.mkdir()
        (preparation / "prepared.yaml").write_text(HELD)
    pull(device, preparation)
    prepared = preparation / "prepared.yaml"
    found = None if not prepared.is_file() else "held" if prepared.read_text() == HELD else "device"
    assert found == after
    if found == "device":
        assert yaml.safe_load(prepared.read_text())["cases"] == [listed_entry("a")]
        assert (preparation / "skipped.yaml").is_file()
