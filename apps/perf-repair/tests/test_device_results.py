"""The device folder a command reads: a results root's devices, the one selected, the flag and settings that name it; app ids under it."""
import argparse
import json

import pytest

from cryptobench.shared import paths
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.paths import Results, RunTree
from perfrepair.app.facts.path_id import app_id, path_id, unit_id
from perfrepair.config.args import add_config_arg, load_settings
from perfrepair.config.device_results import _warn_if_temp, add_device_results_arg, device_root, fill_device_results, select_device
from testkit.compare import Matches
from testkit.files import tree

DEVICE = {"manifest.yaml": "schemaVersion: 1\n"}
STOPPED = {"manifest.yaml": "schemaVersion: 1\npartial: {reason: interrupted}\n", "rows.json": "{}"}


def parsed(tmp_path, settings, flag=None, root=None):
    (tmp_path / "c.yaml").write_text(settings)
    parser = argparse.ArgumentParser()
    add_device_results_arg(parser)
    add_config_arg(parser)
    return parser, parser.parse_args(["--perfrepair-config", str(tmp_path / "c.yaml"), *(["--device-results", str(flag)] if flag else []),
                                      *(["--results-root", str(root)] if root else [])])


def refusal(call, tmp):
    """call's folder relative to tmp, or its refusal line with tmp written {tmp}."""
    try:
        return call().relative_to(tmp).as_posix()
    except InputError as e:
        return str(e).replace(str(tmp), "{tmp}")


@pytest.mark.parametrize("layout, devices", [
    pytest.param({"a": DEVICE, "failed": {"discovery": {}}, ".staging-x": {"discovery": {}}, "pipeline.log": ""}, ["a"],
                 id="only-a-folder-with-a-manifest"),
    pytest.param({"a": STOPPED}, [], id="a-stopped-benchmark-with-a-partial-manifest"),
])
def test_devices(tmp_path, layout, devices):
    tree(tmp_path, layout)
    assert Results(tmp_path).devices() == devices


# id, the root's device folders, the id asked for -> the folder's name or the refusal
SELECTED = [
    ("the-only-device-without-a-setting", ["a"], None, "a"),
    ("several-devices-list-them", ["a", "b"], None, "several_device_results: {tmp} holds a, b; set device.id or pass --device-results"),
    ("an-id-selects", ["a", "b"], "b", "b"),
    ("an-absent-id-never-falls-back", ["a", "b"], "c", "device_not_in_results: c; {tmp} holds ['a', 'b']"),
    ("an-empty-root-says-to-run-the-benchmark", [], None, "no_device_results: {tmp} holds no <device id>/manifest.yaml; run the benchmark"),
]


@pytest.mark.parametrize("devices, wanted, selected", [pytest.param(*row[1:], id=row[0]) for row in SELECTED])
def test_select_device(tmp_path, devices, wanted, selected):
    tree(tmp_path, {d: DEVICE for d in devices})
    assert refusal(lambda: select_device(tmp_path, wanted), tmp_path) == selected


# id, results/ layout, perfrepair.yaml, --device-results (under tmp), --results-root given -> the folder (under tmp) or the refusal
FILLED = [
    ("the-settings-reach-the-folder", {"a": DEVICE, "b": DEVICE}, "device: {id: b}\n", None, True, "results/b"),
    ("the-flag-outranks-the-settings", {}, "device: {id: b}\n", "mine", True, "mine"),
    ("a-bad-id-stops-before-the-only-device", {"a": DEVICE}, "device: {id: 3}\n", None, True,
     Matches(r"invalid: device\.id 3, .*")),
    ("a-root-given-as-the-device-folder", {"a": DEVICE}, "", "results", False,
     "not_device_results: {tmp}/results has no manifest.yaml; pass <root>/<device id>"),
    ("a-stopped-benchmark-is-not-device-results", {"a": STOPPED}, "", "results/a", False,
     "not_device_results: {tmp}/results/a has no manifest.yaml; pass <root>/<device id>"),
]


@pytest.mark.parametrize("layout, settings, flag, root, folder", [pytest.param(*row[1:], id=row[0]) for row in FILLED])
def test_fill_device_results(tmp_path, layout, settings, flag, root, folder):
    tree(tmp_path / "results", layout)
    parser, args = parsed(tmp_path, settings, flag and tmp_path / flag, tmp_path / "results" if root else None)
    assert refusal(lambda: fill_device_results(parser, args) or args.device_results, tmp_path) == folder


@pytest.mark.parametrize("command", [fill_device_results, lambda parser, args: device_root(parser, args, load_settings(parser, args))],
                         ids=["fill_device_results", "device_root"])
def test_neither_flag_is_a_usage_error_naming_both(tmp_path, capsys, command):
    parser, args = parsed(tmp_path, "")
    with pytest.raises(SystemExit):
        command(parser, args)
    assert "--device-results" in capsys.readouterr().err


def test_a_temporary_folder_warns_once_and_another_does_not(tmp_path, caplog):
    _warn_if_temp(tmp_path)
    _warn_if_temp(tmp_path)
    _warn_if_temp(paths.code_root() / "results" / "x")
    [message] = caplog.messages
    assert message.startswith(f"results_in_temp: {tmp_path} ")


def test_the_path_id_is_slug_safe_and_follows_the_absolute_path(tmp_path):
    (tmp_path / "my app!").mkdir()
    (tmp_path / "other" / "my app!").mkdir(parents=True)
    made = path_id(tmp_path / "my app!")
    assert made == Matches(r"my-app-[0-9a-z]{8}")
    assert made == path_id(tmp_path / "other" / ".." / "my app!")
    assert made != path_id(tmp_path / "other" / "my app!")
    assert path_id("/") == Matches(r"app-.*")


def test_a_project_root_finds_its_unit_of_a_multi_root_folder(tmp_path):
    mono, folder = tmp_path / "mono", tmp_path / "device" / unit_id(path_id(tmp_path / "mono"), "sub/android")
    folder.mkdir(parents=True)
    (folder / "app.json").write_text(json.dumps({"root": str((mono / "sub/android").resolve())}))
    (tmp_path / "device" / "grouping").mkdir()
    assert folder.name.endswith(".sub.android") and RunTree(tmp_path / "device").apps() == [folder]
    assert app_id(tmp_path / "device", mono / "sub/android") == folder.name
    assert app_id(tmp_path / "device", tmp_path / "elsewhere") == path_id(tmp_path / "elsewhere")


def test_validation_reports_several_devices_as_its_error_line(tmp_path, capsys):
    from perfrepair.validation.__main__ import main as validation
    tree(tmp_path / "results", {"a": DEVICE, "b": DEVICE})
    assert validation(["--results-root", str(tmp_path / "results")]) == 1
    assert capsys.readouterr().err.splitlines()[-1].startswith("error: several_device_results: ")
