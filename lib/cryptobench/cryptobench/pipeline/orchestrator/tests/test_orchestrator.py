"""A session run on the fake worker: groups in order, each worker's serial, suppression and discovery keys; a skip, failure, stop or broken
board ends only what it must, and the summary, index and logs say so."""
import io
import pathlib
import re
import sys
from dataclasses import dataclass

import pytest
import yaml

from cryptobench.pipeline.orchestrator import run as session_run, worker
from cryptobench.shared.device import attached
from cryptobench.pipeline.orchestrator.board import StatusBoard
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.flags import LEVEL_ENV
from cryptobench.shared.process import stop as process_stop
from testkit.fakes import WORKER
from testkit.fakes.device_rows import EMU, PIXEL, SAMSUNG

# every row starts the fake worker as a child
pytestmark = pytest.mark.process

SUITES = ("global", "tier1", "tier2", "fails", "sleeps", "skipped", "killed", "hungup", "levels", "deaf")
LISTED = "devices: {select: listed}\n"
HOST = "host: {benchmark: true}\n"
PIXEL_ONLY = "targets: {56301AAAA00001: {}}\n"
WORKER_CODES = {"worker_started": "start: ", "worker_ended": ""}
HOST_SHARES = ("host_shares_group: order 0 has the host and 56301AAAA00001; they run one after another, the host last in this group and before any "
               "later group")


def defaults(*suites):
    return f"defaults: {{config: global.yaml, suites: [{', '.join(f'{s}.yaml' for s in suites)}]}}\n"


def fake(target, config, results, passed):
    mode = "--bench" if target.transport is None else "--device"
    return [sys.executable, str(WORKER), "--config", str(config), "--results", str(results), "--per-suite", mode, *passed]


class Broken(io.StringIO):
    """A status stream that closes after its first line, as a terminal piped into a closed reader."""
    def write(self, text):
        if self.getvalue():
            raise BrokenPipeError(32, "Broken pipe")
        return super().write(text)


@dataclass
class Session:
    rows: list
    board: str
    folder: pathlib.Path
    out: str
    stops: list
    raised: BaseException | None

    def lines(self, name):
        path = self.folder / name
        return path.read_text().splitlines() if path.is_file() else []

    def summary(self, width=4):
        return [line.split()[:width] for line in self.lines("summary.txt")[1:]]

    def logged(self, word):
        """The session's crypto.log records whose text starts with word, as `<word> <target suite>: <rest>`; a worker's start is `start:`, its
        end its state; a notice is `notice: <its line>`."""
        found = []
        for text in self.lines("crypto.log"):
            level, rest = re.match(r"\S+ \[(\w+)\] (.*)", text).groups()
            if word == "notice:":
                found += [f"notice: {rest}"] if level == "notice" else []
                continue
            code, _, after = rest.partition(": ")
            if code in WORKER_CODES:
                subject, said = after.split(": ", 1)
                said = WORKER_CODES[code] + said
            else:
                subject, said = rest.split(": ", 1) if f": {word} " in f": {rest}" and not rest.startswith(word) else (None, rest)
            if said.startswith(word):
                found.append(f"{word} {subject}: {said[len(word) + 1:]}" if subject else said)
        return found


def run_session(tmp_path, monkeypatch, capsys, text, env=(), interrupt_at=None, grace=None, stop=None, board=None):
    """Runs session.yaml = text on the fake worker against adb rows PIXEL, EMU and SAMSUNG; knobs: env, a Ctrl-C at the n-th poll, the stop grace,
    Worker.stop spied ("spy") or forbidden ("never"), a broken board."""
    monkeypatch.setattr(session_run, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(attached, "enumerate_devices", lambda _adb: [PIXEL, EMU, SAMSUNG])
    monkeypatch.setattr(attached.Device, "require_adb", lambda self: None)
    monkeypatch.setattr(attached.paths, "user_devices", lambda: tmp_path / "devices.yaml")
    monkeypatch.delenv("ANDROID_SERIAL", raising=False)
    for name, value in dict(env).items():
        monkeypatch.setenv(name, value)
    for name in SUITES:
        (tmp_path / f"{name}.yaml").write_text("schemaVersion: 1\nselection: {testSet: x.yaml}\nrun: {seed: 1}\n")
    if grace is not None:
        monkeypatch.setattr(process_stop, "PIPELINE_GRACE_SECONDS", grace)
    if interrupt_at is not None:
        real_sleep, polls = session_run.time.sleep, []

        def sleep(seconds):
            polls.append(seconds)
            if len(polls) == interrupt_at:
                raise KeyboardInterrupt
            real_sleep(seconds)
        monkeypatch.setattr(session_run.time, "sleep", sleep)
    stops, real_stop = [], session_run.Worker.stop
    if stop:
        monkeypatch.setattr(session_run.Worker, "stop", lambda self, *a: stops.append(self.command) or (
            pytest.fail("a finished worker was stopped") if stop == "never" else real_stop(self, *a)))
    (tmp_path / "session.yaml").write_text("schemaVersion: 1\nname: s\n" + text)
    shown = Broken() if board == "broken" else io.StringIO()
    rows, raised = None, None
    log_attach.attach(log_attach.LIBRARY_ROOT, ())
    try:
        with log_attach.command_run():
            rows = session_run.run_session(tmp_path / "session.yaml", tmp_path / "results", lambda: tmp_path / "global.yaml", [], fake,
                                           StatusBoard(shown))
    except BaseException as error:
        raised = error
    finally:
        log_attach.SINK.close()
    return Session(rows, shown.getvalue(), tmp_path / "results/sessions/s", capsys.readouterr().out, stops, raised)


def in_order(s):
    assert [(r.target, r.suite, r.state) for r in s.rows] == [("56301AAAA00001", "tier1", "finished"), ("emulator:cb-api33", "tier1", "finished"),
                                                             ("emulator:cb-api33", "tier2", "finished"), ("host", "tier1", "finished")]
    assert [line[len("start: "):].split(": ")[0] for line in s.logged("start:")] == ["56301AAAA00001 tier1", "emulator:cb-api33 tier1",
                                                                                   "emulator:cb-api33 tier2", "host tier1"]
    assert "serial:    emulator-5554 --device True" in s.lines("emulator-cb-api33/tier2.log")
    assert "serial:    - --bench True" in s.lines("host/tier1.log")
    generated = (s.folder / "emulator-cb-api33/tier2.global.yaml").read_text()
    assert f"testSet: {s.folder.parents[2] / 'tier2.yaml'}" in generated and "seed: 1" in generated
    assert s.rows[0].results.endswith("/dev-56301AAAA00001/tier1")
    listed = yaml.safe_load((s.folder / "index.yaml").read_text())
    assert [(r["target"], r["suite"], r["state"]) for r in listed["runs"]] == [(r.target, r.suite, r.state) for r in s.rows] and listed["cases"] == []
    return True


def never_held(s):
    assert s.lines("summary.txt")[0].split() == ["target", "suite", "state", "code", "results"]
    assert s.summary() == [["R58N00000001", "-", "skipped", "device_unauthorized"], ["56301AAAA00001", "fails", "failed", "device_lost"],
                           ["host", "tier1", "finished", "-"]]
    assert s.logged("skipped:") == ["skipped:   R58N00000001: device_unauthorized: R58N00000001 is unauthorized; unlock it"]
    assert s.logged("failed:") == ["failed: 56301AAAA00001 fails: device_lost: adb shell: error: closed"]
    assert s.lines("R58N00000001/target.log")[-1].endswith("session: skipped: device_unauthorized: R58N00000001 is unauthorized; unlock it")
    assert s.lines("56301AAAA00001/fails.log")[-1].endswith("session: worker_ended: failed: device_lost: adb shell: error: closed")
    return True


def all_skipped(s):
    assert [(r.suite, r.state, r.code) for r in s.rows] == [("skipped", "all_skipped", "all_cases_skipped"), ("tier1", "finished", None)]
    assert s.summary()[0] == ["56301AAAA00001", "skipped", "all_skipped", "all_cases_skipped"]
    assert s.logged("all_skipped:")[0].startswith("all_skipped: 56301AAAA00001 skipped: all_cases_skipped: every case of CryptoBenchmark")
    return True


def started_with(ending):
    def check(s):
        started = s.logged("start:")
        assert started and all(any(line.endswith(e) for e in ending) for line in started), started
        return True
    return check


def discovery_keys(s):
    store = s.folder.parents[2] / "store"
    started_with([f"--discovery verify --probe-store {store}"])(s)
    assert len(s.logged("start:")) == 4
    assert s.logged("skipped:") == ["skipped:   host: discovery_not_applicable: host: discovery verify: verify checks a device's stored probe"]
    return True


def suppressed(given, pixel, emulator):
    def check(s):
        assert f"suppress:  {pixel}" in s.lines("56301AAAA00001/tier1.log")
        assert f"suppress:  {emulator}" in s.lines("emulator-cb-api33/tier1.log")
        assert "suppress:  -" in s.lines("host/tier1.log") and "suppress_errors_by_kind: host" not in s.out
        for name, (value, kind) in {"56301AAAA00001": (pixel, "physical"), "emulator:cb-api33": (emulator, "emulator")}.items():
            line = f"suppress_errors_by_kind: {name}: {kind} target gets suppressErrors {value or 'none'} (session gave {given or 'none'})"
            changed = set(filter(None, map(str.strip, given.split(",")))) != set(filter(None, value.split(",")))
            assert (f"notice: {line}" in s.out) == changed and s.out.count(line) == changed
            assert any(entry.endswith(f"session: {line}") for entry in s.lines(f"{name.replace(':', '-')}/target.log")) == changed
        return True
    return pytest.param(HOST + "devices: {emulators: true}\n" + defaults("tier1", "tier2"), {"env": {"CRYPTOBENCH_SUPPRESS_ERRORS": given}}, None,
                        check, id=f"suppress-{given.replace(', ', '+') or 'none'}")


def stopped_after(*rows, line=None):
    def check(s):
        assert s.summary() == [list(row) for row in rows]
        assert line is None or line(s)
        return True
    return check


ROWS = [
    pytest.param(f"devices: {{emulators: true}}\n{HOST}{defaults('tier1')}targets:\n  emulator:cb-api33: {{order: 1, suites: [tier1.yaml, tier2.yaml]}}\n",
                 {}, None, in_order, id="groups-in-order-serial-each-host-last-index"),
    pytest.param(f"{LISTED}{HOST}{defaults('tier1')}targets:\n  R58N00000001: {{}}\n  56301AAAA00001: {{suites: [fails.yaml]}}\n", {},
                 (CommandError, "^session_incomplete: 2 of 3 rows did not finish; see .*summary.txt"), never_held,
                 id="failed-or-skipped-never-holds-the-next-group"),
    pytest.param(LISTED + defaults("skipped", "tier1") + PIXEL_ONLY, {}, None, all_skipped, id="all-skipped-row-session-completes"),
    pytest.param(LISTED + defaults("tier1") + "targets: {R58N00000001: {}}\n", {}, (InputError, "^nothing_to_measure"),
                 lambda s: s.summary(3) == [["R58N00000001", "-", "skipped"]], id="nothing-to-measure-writes-the-summary"),
    pytest.param(LISTED + defaults("tier1") + PIXEL_ONLY, {"env": {"ANDROID_SERIAL": "R58N00000001"}}, None,
                 lambda s: "notice: android_serial_ignored: ANDROID_SERIAL is set; each device target gets its own serial" in s.out
                 and "serial:    56301AAAA00001 --device True" in s.lines("56301AAAA00001/tier1.log"), id="inherited-serial-ignored"),
    pytest.param(LISTED + HOST + defaults("sleeps") + PIXEL_ONLY, {"interrupt_at": 3}, (KeyboardInterrupt, None),
                 stopped_after(("56301AAAA00001", "sleeps", "stopped", "interrupted"), ("host", "sleeps", "not", "started"),
                               line=lambda s: "error: interrupted: stopped by SIGTERM" in s.lines("56301AAAA00001/sleeps.log")),
                 id="stop-reaches-the-running-worker"),
    pytest.param(LISTED + defaults("tier1") + PIXEL_ONLY, {}, None, lambda s: s.board.splitlines()[-1] == "target:    56301AAAA00001: tier1: finished",
                 id="board-line-on-status-change"),
    pytest.param("discovery: verify\nprobeStore: store\ndevices: {emulators: true}\n" + HOST + defaults("tier1", "tier2"), {},
                 (CommandError, "^session_incomplete: 1 of 5 rows"), discovery_keys, id="discovery-keys-reach-every-worker"),
    pytest.param("discovery: keep\n" + HOST + LISTED + defaults("tier1") + PIXEL_ONLY, {}, None,
                 started_with(["--per-suite --device --discovery keep", "--per-suite --bench --discovery keep"]), id="mode-reaches-the-host"),
    pytest.param(LISTED + defaults("tier1") + PIXEL_ONLY, {}, None, lambda s: "--discovery" not in s.logged("start:")[0], id="no-discovery-default"),
    suppressed("", "", "EMULATOR"), suppressed("EMULATOR", "", "EMULATOR"), suppressed("UNLOCKED, EMULATOR", "UNLOCKED", "UNLOCKED,EMULATOR"),
    suppressed("UNLOCKED", "UNLOCKED", "UNLOCKED,EMULATOR"),
    pytest.param(LISTED + HOST + defaults("tier1") + PIXEL_ONLY, {}, None, lambda s: "host_shares_group" not in s.out,
                 id="host-after-the-phones-no-notice"),
    pytest.param(LISTED + HOST + defaults("tier1") + "targets: {56301AAAA00001: {}, host: {order: 0}}\n", {}, None,
                 lambda s: f"notice: {HOST_SHARES}" in s.out and f"notice: {HOST_SHARES}" in s.logged("notice:")
                 and [(r.target, r.state) for r in s.rows] == [("56301AAAA00001", "finished"), ("host", "finished")], id="host-in-a-phone-group-notice"),
    pytest.param(LISTED + defaults("killed", "hungup", "tier1") + PIXEL_ONLY, {}, (CommandError, "^session_incomplete: 2 of 3 rows"),
                 lambda s: s.logged("failed:") == ["failed: 56301AAAA00001 killed: subprocess_failed: pipeline.py ended by SIGKILL",
                                                   "failed: 56301AAAA00001 hungup: subprocess_failed: pipeline.py ended by SIGHUP"]
                 and s.summary(3)[-1] == ["56301AAAA00001", "tier1", "finished"], id="signal-the-session-did-not-send-is-failed"),
    pytest.param(LISTED + HOST + defaults("sleeps") + PIXEL_ONLY, {"board": "broken", "stop": "spy"}, (BrokenPipeError, None),
                 stopped_after(("56301AAAA00001", "sleeps", "stopped", "-"), ("host", "sleeps", "not", "started"),
                               line=lambda s: len(s.stops) == 1 and sum(t.split("] ", 1)[-1].startswith("summary:") for t in s.lines("crypto.log")) == 1),
                 id="broken-board-stops-once-summary-once"),
    pytest.param(LISTED + defaults("tier1") + PIXEL_ONLY, {"stop": "never"}, None, lambda s: [r.state for r in s.rows] == ["finished"],
                 id="finished-worker-never-stopped"),
    pytest.param(LISTED + defaults("deaf") + PIXEL_ONLY, {"interrupt_at": 3, "grace": 0.5}, (KeyboardInterrupt, None),
                 stopped_after(("56301AAAA00001", "deaf", "stopped", "subprocess_failed"),
                               line=lambda s: s.logged("stopped:") == ["stopped: 56301AAAA00001 deaf: subprocess_failed: pipeline.py ended by SIGKILL"]),
                 id="deaf-worker-killed-after-the-grace"),
    pytest.param(LISTED + defaults("levels") + PIXEL_ONLY, {"env": {LEVEL_ENV: "error"}}, (CommandError, "^session_incomplete: 1 of 1 rows"),
                 lambda s: [line for line in s.lines("56301AAAA00001/levels.log") if " session: " not in line] == [
                     "debug: probing", "warning: plan_not_pulled: x"],
                 id="failed-before-results-keeps-every-level"),
]


@pytest.mark.parametrize("text, knobs, raised, check", ROWS)
def test_session_run(text, knobs, raised, check, tmp_path, monkeypatch, capsys):
    session = run_session(tmp_path, monkeypatch, capsys, text, **knobs)
    if raised:
        assert type(session.raised) is raised[0] and (raised[1] is None or re.match(raised[1], str(session.raised))), session.raised
    else:
        assert session.raised is None, session.raised
    assert check(session) is True


# a worker's exit without an error line -> how it ended
ENDED = [(-9, "ended by SIGKILL"), (-15, "ended by SIGTERM"), (130, "ended by SIGINT"), (143, "ended by SIGTERM"), (137, "ended by SIGKILL"), (1, "exited 1")]


@pytest.mark.parametrize("code, value", ENDED, ids=[str(code) for code, _ in ENDED])
def test_how_a_worker_ended(code, value):
    assert worker.ended(code) == value
