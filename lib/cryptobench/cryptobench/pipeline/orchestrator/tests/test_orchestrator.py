import io
import pathlib
import re
import sys

import pytest
import yaml

from cryptobench.pipeline.orchestrator import run as session_run
from cryptobench.pipeline.orchestrator.board import StatusBoard
from cryptobench.shared.device.probe import DeviceRow
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.attach import attach, command_run

FAKE = pathlib.Path(__file__).with_name("fake_worker.py")
PIXEL = DeviceRow("56301AAAA00001", "56301AAAA00001", "device", "physical", "Pixel 10", 37, "usb")
EMU = DeviceRow("emulator:cb-api33", "emulator-5554", "device", "emulator", "sdk", 33, "emulator")
SAMSUNG = DeviceRow("R58N00000001", "R58N00000001", "unauthorized", connection="usb", reason="device_unauthorized: R58N00000001 is unauthorized; unlock it")


def fake(target, config, results, passed):
    mode = "--bench" if target.transport is None else "--device"
    return [sys.executable, str(FAKE), "--config", str(config), "--results", str(results), "--per-suite", mode, *passed]


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(session_run, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(session_run.session_plan.probe, "enumerate_devices", lambda _adb: [PIXEL, EMU, SAMSUNG])
    monkeypatch.setattr(session_run.session_plan.Device, "require_adb", lambda self: None)
    monkeypatch.setattr(session_run.session_plan.paths, "user_devices", lambda: tmp_path / "devices.yaml")
    monkeypatch.delenv("ANDROID_SERIAL", raising=False)
    for name in ("global.yaml", "tier1.yaml", "tier2.yaml", "fails.yaml", "sleeps.yaml", "skipped.yaml", "killed.yaml", "hungup.yaml"):
        (tmp_path / name).write_text("schemaVersion: 1\nselection: {testSet: x.yaml}\nrun: {seed: 1}\n")

    def run(text):
        (tmp_path / "session.yaml").write_text("schemaVersion: 1\nname: s\n" + text)
        board = io.StringIO()
        attach(LOG_ROOT, ())
        try:
            with command_run():
                return session_run.run_session(tmp_path / "session.yaml", tmp_path / "results", lambda: tmp_path / "global.yaml", [], fake,
                                               StatusBoard(board)), board.getvalue()
        finally:
            run.folder = tmp_path / "results/sessions/s"
            log_attach.SINK.close()
    return run


def lines(path):
    return path.read_text().splitlines()


LOG_ROOT = log_attach.LIBRARY_ROOT


WORKER = {"worker_started": "start: ", "worker_ended": ""}


def logged(folder, word):
    """The session's crypto.log records whose text starts with word, as `<word> <target suite>: <rest>`; a worker's start is `start:`, its end its
    state; a notice is `notice: <its line>`."""
    found = []
    for text in lines(folder / "crypto.log"):
        level, rest = re.match(r"\S+ \[(\w+)\] (.*)", text).groups()
        if word == "notice:":
            found += [f"notice: {rest}"] if level == "notice" else []
            continue
        code, _, after = rest.partition(": ")
        if code in WORKER:
            subject, said = after.split(": ", 1)
            said = WORKER[code] + said
        else:
            subject, said = rest.split(": ", 1) if f": {word} " in f": {rest}" and not rest.startswith(word) else (None, rest)
        if said.startswith(word):
            found.append(f"{word} {subject}: {said[len(word) + 1:]}" if subject else said)
    return found


def test_groups_run_in_order_each_worker_with_its_serial_and_the_host_last(session):
    rows, _ = session("devices: {emulators: true}\nhost: {benchmark: true}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\n"
                      "targets:\n  emulator:cb-api33: {order: 1, suites: [tier1.yaml, tier2.yaml]}\n")
    folder = session.folder
    assert [(r.target, r.suite, r.state) for r in rows] == [("56301AAAA00001", "tier1", "finished"), ("emulator:cb-api33", "tier1", "finished"),
                                                           ("emulator:cb-api33", "tier2", "finished"), ("host", "tier1", "finished")]
    assert [line[len("start: "):].split(": ")[0] for line in logged(folder, "start:")] == ["56301AAAA00001 tier1", "emulator:cb-api33 tier1",
                                                                                 "emulator:cb-api33 tier2", "host tier1"]
    assert "serial:    emulator-5554 --device True" in lines(folder / "emulator-cb-api33/tier2.log")
    assert "serial:    - --bench True" in lines(folder / "host/tier1.log")
    generated = (folder / "emulator-cb-api33/tier2.global.yaml").read_text()
    assert f"testSet: {pathlib.Path(folder).parents[2] / 'tier2.yaml'}" in generated and "seed: 1" in generated
    assert rows[0].results.endswith("/dev-56301AAAA00001/tier1")
    listed = yaml.safe_load((folder / "index.yaml").read_text())
    assert [(r["target"], r["suite"], r["state"]) for r in listed["runs"]] == [(r.target, r.suite, r.state) for r in rows] and listed["cases"] == []


def test_a_failed_or_skipped_target_never_holds_the_next_group(session):
    with pytest.raises(CommandError, match="^session_incomplete: 2 of 3 rows did not finish; see .*summary.txt"):
        session("devices: {select: listed}\nhost: {benchmark: true}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\n"
                "targets:\n  R58N00000001: {}\n  56301AAAA00001: {suites: [fails.yaml]}\n")
    folder = session.folder
    summary = lines(folder / "summary.txt")
    assert summary[0].split() == ["target", "suite", "state", "code", "results"]
    assert [line.split()[:4] for line in summary[1:]] == [["R58N00000001", "-", "skipped", "device_unauthorized"],
                                                         ["56301AAAA00001", "fails", "failed", "device_lost"], ["host", "tier1", "finished", "-"]]
    assert logged(folder, "skipped:") == ["skipped:   R58N00000001: device_unauthorized: R58N00000001 is unauthorized; unlock it"]
    assert logged(folder, "failed:") == ["failed: 56301AAAA00001 fails: device_lost: adb shell: error: closed"]
    assert lines(folder / "R58N00000001/target.log")[-1].endswith("session: skipped: device_unauthorized: R58N00000001 is unauthorized; unlock it")
    assert lines(folder / "56301AAAA00001/fails.log")[-1].endswith("session: worker_ended: failed: device_lost: adb shell: error: closed")


def test_a_run_whose_every_case_is_a_coded_skip_is_an_all_skipped_row_and_the_session_completes(session):
    rows, _ = session("devices: {select: listed}\ndefaults: {config: global.yaml, suites: [skipped.yaml, tier1.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    assert [(r.suite, r.state, r.code) for r in rows] == [("skipped", "all_skipped", "all_cases_skipped"), ("tier1", "finished", None)]
    summary = lines(session.folder / "summary.txt")
    assert summary[1].split()[:4] == ["56301AAAA00001", "skipped", "all_skipped", "all_cases_skipped"]
    assert logged(session.folder, "all_skipped:")[0].startswith("all_skipped: 56301AAAA00001 skipped: all_cases_skipped: every case of CryptoBenchmark")


def test_nothing_to_measure_still_writes_the_summary(session):
    with pytest.raises(InputError, match="^nothing_to_measure"):
        session("devices: {select: listed}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\ntargets: {R58N00000001: {}}\n")
    assert lines(session.folder / "summary.txt")[1].split()[:3] == ["R58N00000001", "-", "skipped"]


def test_an_inherited_serial_is_ignored_with_a_notice(session, monkeypatch, capsys):
    monkeypatch.setenv("ANDROID_SERIAL", "R58N00000001")
    session("devices: {select: listed}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    assert "notice: android_serial_ignored: ANDROID_SERIAL is set; each device target gets its own serial" in capsys.readouterr().out
    assert "serial:    56301AAAA00001 --device True" in lines(session.folder / "56301AAAA00001/tier1.log")


def test_a_stop_reaches_the_running_worker_and_the_rest_never_start(session, monkeypatch):
    real_sleep, polls = session_run.time.sleep, []

    def sleep(seconds):
        polls.append(seconds)
        if len(polls) == 3:
            raise KeyboardInterrupt
        real_sleep(seconds)
    monkeypatch.setattr(session_run.time, "sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        session("devices: {select: listed}\nhost: {benchmark: true}\ndefaults: {config: global.yaml, suites: [sleeps.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    folder = session.folder
    assert [line.split()[:4] for line in lines(folder / "summary.txt")[1:]] == [["56301AAAA00001", "sleeps", "stopped", "interrupted"],
                                                                               ["host", "sleeps", "not", "started"]]
    assert "error: interrupted: stopped by SIGTERM" in lines(folder / "56301AAAA00001/sleeps.log")


def test_the_board_prints_a_line_when_a_targets_status_changes(session):
    _, board = session("devices: {select: listed}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    assert board.splitlines()[-1] == "target:    56301AAAA00001: tier1: finished"


def test_every_worker_command_carries_the_session_discovery_keys(session):
    with pytest.raises(CommandError, match="^session_incomplete: 1 of 5 rows"):
        session("discovery: verify\nprobeStore: store\ndevices: {emulators: true}\nhost: {benchmark: true}\n"
                "defaults: {config: global.yaml, suites: [tier1.yaml, tier2.yaml]}\n")
    store = pathlib.Path(session.folder).parents[2] / "store"
    started = logged(session.folder, "start:")
    assert len(started) == 4 and all(line.endswith(f"--discovery verify --probe-store {store}") for line in started)
    assert logged(session.folder, "skipped:") == ["skipped:   host: discovery_not_applicable: host: discovery verify: verify checks a device's stored probe"]


def test_a_mode_every_kind_takes_reaches_the_host_worker_too(session):
    session("discovery: keep\nhost: {benchmark: true}\ndevices: {select: listed}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\n"
            "targets: {56301AAAA00001: {}}\n")
    started = logged(session.folder, "start:")
    assert [line.split(": ")[1] for line in started] == ["56301AAAA00001 tier1", "host tier1"]
    assert all(line.endswith("--per-suite --device --discovery keep") or line.endswith("--per-suite --bench --discovery keep") for line in started)


def test_unwritten_discovery_keys_leave_the_worker_default(session):
    session("devices: {select: listed}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    assert "--discovery" not in logged(session.folder, "start:")[0]


@pytest.mark.parametrize("given, pixel, emulator", [
    ("", "", "EMULATOR"),
    ("EMULATOR", "", "EMULATOR"),
    ("UNLOCKED, EMULATOR", "UNLOCKED", "UNLOCKED,EMULATOR"),
    ("UNLOCKED", "UNLOCKED", "UNLOCKED,EMULATOR"),
])
def test_emulator_suppression_follows_each_device_targets_kind_and_the_host_gets_none(session, monkeypatch, capsys, given, pixel, emulator):
    monkeypatch.setenv("CRYPTOBENCH_SUPPRESS_ERRORS", given)
    session("devices: {emulators: true}\nhost: {benchmark: true}\ndefaults: {config: global.yaml, suites: [tier1.yaml, tier2.yaml]}\n")
    folder = session.folder
    assert f"suppress:  {pixel}" in lines(folder / "56301AAAA00001/tier1.log")
    assert f"suppress:  {emulator}" in lines(folder / "emulator-cb-api33/tier1.log")
    assert "suppress:  -" in lines(folder / "host/tier1.log")
    out = capsys.readouterr().out
    expected = {"56301AAAA00001": (pixel, "physical"), "emulator:cb-api33": (emulator, "emulator")}
    for name, (value, kind) in expected.items():
        line = f"suppress_errors_by_kind: {name}: {kind} target gets suppressErrors {value or 'none'} (session gave {given or 'none'})"
        changed = set(filter(None, map(str.strip, given.split(",")))) != set(filter(None, value.split(",")))
        assert (f"notice: {line}" in out) == changed
        target_log = folder / f"{name.replace(':', '-')}/target.log"
        assert any(entry.endswith(f"session: {line}") for entry in (lines(target_log) if target_log.is_file() else [])) == changed
        assert out.count(line) == changed
    assert "suppress_errors_by_kind: host" not in out


def test_a_host_after_the_phones_gets_no_shared_group_notice(session, capsys):
    session("devices: {select: listed}\nhost: {benchmark: true}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    assert "host_shares_group" not in capsys.readouterr().out


def test_a_host_in_a_phone_group_is_a_logged_notice_and_still_runs(session, capsys):
    rows, _ = session("devices: {select: listed}\nhost: {benchmark: true}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\n"
                      "targets: {56301AAAA00001: {}, host: {order: 0}}\n")
    line = "host_shares_group: order 0 has the host and 56301AAAA00001; they run one after another, the host last in this group and before any later group"
    assert f"notice: {line}" in capsys.readouterr().out and f"notice: {line}" in logged(session.folder, "notice:")
    assert [(r.target, r.state) for r in rows] == [("56301AAAA00001", "finished"), ("host", "finished")]


def test_a_worker_that_fails_before_its_results_leaves_every_level_in_its_target_log(tmp_path, monkeypatch):
    from cryptobench.pipeline.orchestrator.worker import Worker
    from cryptobench.shared.log.flags import LEVEL_ENV
    from cryptobench.shared.session.document import HOST
    monkeypatch.setenv(LEVEL_ENV, "error")
    code = ("from cryptobench.shared.log.flags import LogParser; from cryptobench.shared.log.crypto_log import process_log; "
            "LogParser().parse_args([]); process_log.crypto_log(10, None, 'probing'); process_log.crypto_log(30, 'plan_not_pulled', 'x'); "
            "raise SystemExit(1)")
    worker = Worker([sys.executable, "-c", code], None, HOST, tmp_path / "host/tier1.log")
    worker.start()
    worker.process.wait()
    assert worker.transcript() == ["debug: probing", "warning: plan_not_pulled: x"]


def test_a_worker_ended_by_a_signal_the_session_did_not_send_is_failed_and_the_session_goes_on(session):
    with pytest.raises(CommandError, match="^session_incomplete: 2 of 3 rows"):
        session("devices: {select: listed}\ndefaults: {config: global.yaml, suites: [killed.yaml, hungup.yaml, tier1.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    assert logged(session.folder, "failed:") == ["failed: 56301AAAA00001 killed: subprocess_failed: pipeline.py ended by SIGKILL",
                                                 "failed: 56301AAAA00001 hungup: subprocess_failed: pipeline.py ended by SIGHUP"]
    assert lines(session.folder / "summary.txt")[-1].split()[:3] == ["56301AAAA00001", "tier1", "finished"]


class Broken(io.StringIO):
    """A status stream that closes after its first line, as a terminal piped into a closed reader."""
    def write(self, text):
        if self.getvalue():
            raise BrokenPipeError(32, "Broken pipe")
        return super().write(text)


def test_a_broken_board_stops_the_running_worker_and_writes_the_summary_once(tmp_path, session, monkeypatch):
    stops = []
    real_stop = session_run.Worker.stop
    monkeypatch.setattr(session_run.Worker, "stop", lambda self, *a: stops.append(self.command) or real_stop(self, *a))
    (tmp_path / "session.yaml").write_text("schemaVersion: 1\nname: s\ndevices: {select: listed}\nhost: {benchmark: true}\n"
                                           "defaults: {config: global.yaml, suites: [sleeps.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    attach(LOG_ROOT, ())
    with pytest.raises(BrokenPipeError), command_run():
        session_run.run_session(tmp_path / "session.yaml", tmp_path / "results", lambda: tmp_path / "global.yaml", [], fake, StatusBoard(Broken()))
    log_attach.SINK.close()
    folder = tmp_path / "results/sessions/s"
    assert len(stops) == 1
    assert [line.split()[:4] for line in lines(folder / "summary.txt")[1:]] == [["56301AAAA00001", "sleeps", "stopped", "-"], ["host", "sleeps", "not", "started"]]
    assert sum(text.split("] ", 1)[-1].startswith("summary:") for text in lines(folder / "crypto.log")) == 1


def test_a_worker_that_finishes_is_never_stopped(session, monkeypatch):
    monkeypatch.setattr(session_run.Worker, "stop", lambda self, *a: pytest.fail("a finished worker was stopped"))
    rows, _ = session("devices: {select: listed}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\ntargets: {56301AAAA00001: {}}\n")
    assert [r.state for r in rows] == ["finished"]
