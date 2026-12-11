"""Each instrumentation site's device calls in order against golden/instrumentation_*.txt (UPDATE_GOLDEN=1 rewrites them),
a transport lost mid-step on the probe, check, interop, harness and energy dry pass waited out, and the probe's pass rule."""
import re, tempfile, types

import pytest

import test_device_benchmark_flow as flow
from cryptobench.shared import paths
from cryptobench.shared.device.adb import DeviceError, DeviceLost
from cryptobench.shared.device.reconnect import Reconnect
from cryptobench.stages.discovery.probe.device import probe
from cryptobench.stages.measurement.energy.session import EnergySession
from cryptobench.stages.verification import check, harness, interop_oracle
from test_publish_routes import RoutePhone, routed

RECORDED = ("run", "shell", "instrument", "pull", "pull_optional", "push_files", "force_stop")
LOST = "device_lost: adb shell am instrument: error: closed"


class Recording(RoutePhone):
    """Every outermost device call with its arguments; a lost transport on the first `lose` instrument calls."""

    def __init__(self, folder, lose=0, **options):
        super().__init__(folder, **options)
        self.calls, self.depth, self.lose = [], 0, lose

    def recorded(name):
        def call(self, *arguments, **keywords):
            if self.depth == 0:
                self.calls.append(" ".join([name, *map(str, arguments)]))
            self.depth += 1
            try:
                if name == "instrument" and self.lose:
                    self.lose -= 1
                    raise DeviceLost(LOST)
                if name == "shell" and "perfetto" in arguments[0] and "--background-wait" in arguments[0]:
                    return "4242\n"
                return getattr(RoutePhone, name)(self, *arguments, **keywords)
            finally:
                self.depth -= 1
        return call

    for _name in RECORDED:
        locals()[_name] = recorded(_name)
    del _name

    def state(self):
        return "device"


def normalised(calls, tmp_path):
    text = "".join(f"{c}\n" for c in calls).replace(str(tmp_path), "<tmp>")
    # a plan read without keeping it lands in a fresh temporary folder
    text = re.sub(re.escape(tempfile.gettempdir()) + r"/[^/\s]+/", "<scratch>/", text)
    return re.sub(r"hostMillis \d+", "hostMillis <ms>", text)


OPTIONS = types.SimpleNamespace(suppress_errors="", reconnect_wait_minutes=1, reconnect_poll_seconds=0)


def site_probe(phone, tmp_path):
    probe(phone, tmp_path / "discovery", Reconnect.of(phone, OPTIONS), ("-e", "bundled", "x"))


def site_check(phone, tmp_path):
    check.on_device(phone, OPTIONS, tmp_path / "effective.yaml", tmp_path / "probe.yaml", tmp_path / "trial.yaml", tmp_path / "known.yaml", tmp_path / "check")


def site_interop(phone, tmp_path):
    interop_oracle.on_device(phone, Reconnect.of(phone, OPTIONS), tmp_path / "effective.yaml", tmp_path / "probe.yaml", tmp_path / "trial.yaml", tmp_path / "plan.yaml", tmp_path / "out.yaml")


def site_harness(phone, tmp_path):
    harness.scoped_interop(phone, Reconnect.of(phone, OPTIONS), tmp_path / "scoped")


def site_energy_dry(phone, tmp_path):
    EnergySession(phone, Reconnect.of(phone, OPTIONS)).dry_pass(tmp_path / "config.txt", tmp_path / "dry.perfetto-trace", tmp_path / "calls.json")


SITES = {f.__name__[5:]: f for f in (site_probe, site_check, site_interop, site_harness, site_energy_dry)}


def measure_isolation_case_with_warmup(phone, tmp_path, monkeypatch):
    flow.measured(tmp_path, monkeypatch, {"warmup": {"iterations": 5, "jobs": [], "cases": 3}}, phone=phone)


# each site on a phone listing one case; the measuring session on the default phone
CALLS = {name: (site, ("a",)) for name, site in SITES.items()} | {"measure_isolation_case_with_warmup": (measure_isolation_case_with_warmup, None)}


@pytest.mark.parametrize("name", CALLS)
def test_device_calls(name, tmp_path, monkeypatch, golden):
    site, cases = CALLS[name]
    phone = Recording(tmp_path, **({"cases": cases} if cases else {}))
    site(phone, tmp_path, monkeypatch) if cases is None else site(phone, tmp_path)
    golden(f"instrumentation_{name}.txt", normalised(phone.calls, tmp_path))


@pytest.mark.parametrize("name", SITES)
def test_a_transport_lost_mid_step_is_waited_out_and_the_whole_step_runs_again(name, tmp_path, capsys):
    phone = Recording(tmp_path, lose=1, cases=("a",))
    SITES[name](phone, tmp_path)
    instrumented = [n for n, c in enumerate(phone.calls) if c.startswith("instrument")]
    assert len(instrumented) == 2 and phone.lose == 0
    lost, again = phone.calls[:instrumented[0] + 1], phone.calls[instrumented[0] + 1:]
    # the clears ran again before the second attempt; nothing was pulled from the lost one
    assert not [c for c in lost[lost.index(next(c for c in lost if c.startswith("instrument"))):] if c.startswith("pull")]
    removed = lambda calls: [c for c in calls if c.startswith("shell rm")]
    cleared_again = removed(again[:next(n for n, c in enumerate(again) if c.startswith("instrument"))])
    # the push's run-start clear comes before the step and is not run again
    assert cleared_again and removed(lost)[-len(cleared_again):] == cleared_again
    assert "notice: device_back: after" in capsys.readouterr().out


@pytest.mark.parametrize("route", [{"check": True}, {"interop": "plan"}], ids=["check", "interop"])
def test_a_lost_transport_is_waited_out_on_the_check_and_interop_routes(route, tmp_path, monkeypatch):
    rerun = routed(tmp_path, monkeypatch)
    rerun.phone = Recording(tmp_path, lose=1)
    monkeypatch.setattr("pipeline.Device", lambda *_arguments: rerun.phone)
    flags = {"interop": str(rerun.plan)} if "interop" in route else route
    rerun(**flags)
    assert paths.RunTree(rerun.device).manifest.is_file()
    assert [c.split()[1] for c in rerun.phone.calls if c.startswith("instrument")][-2:] == ["EndToEndCheck" if "check" in route else "InteropCheck"] * 2


def test_a_jetpack_capture_the_shell_cannot_remove_is_one_warning_and_the_probe_still_runs(tmp_path, capsys):
    phone = Recording(tmp_path, cases=("a",))
    shell = phone.shell
    phone.shell = lambda command: "rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied\n" if command.endswith("2>&1; true") else shell(command)
    site_probe(phone, tmp_path)
    assert [c.split()[1] for c in phone.calls if c.startswith("instrument")] == ["DeviceProbe"]
    assert "output_kept: rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied" in capsys.readouterr().out


@pytest.mark.parametrize("output", ["Tests run: 1,  Failures: 1\nnot OK (1 test) here\n", "INSTRUMENTATION_STATUS: stack=x OK (1 test)\n",
                                    "OK (2 tests)\n", "OK (1 tests)\n"],
                         ids=["a-failure-beside-an-ok-word", "ok-inside-a-status-line", "two-tests", "one-tests-misspelt"])
def test_probe_passes_only_on_an_ok_1_test_line(output, tmp_path):
    phone = Recording(tmp_path)
    phone.instrument = lambda *_arguments, **_keywords: output
    with pytest.raises(DeviceError, match="^DeviceProbe failed on the device"):
        site_probe(phone, tmp_path)


def test_interop_pushes_its_plan_with_the_aot_compile_as_check_does(tmp_path):
    for site in (site_interop, site_check):
        phone = Recording(tmp_path, cases=("a",))
        site(phone, tmp_path)
        assert len([c for c in phone.calls if "cmd package compile" in c]) == 2
