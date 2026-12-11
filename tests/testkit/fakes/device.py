"""The phone over adb, faked: an instrumentation per process, one log line per device step, and the host tools' files. Every way a
phone or its energy source misbehaves is a Phone knob; ScriptedShell is the bare shell surface, Recorded a session hook that can fail."""
import contextlib, json, os, pathlib, signal as signals, types

import yaml

from cryptobench.stages.measurement.session import case_isolation, dynamic_temperature  # noqa: E402
from cryptobench.shared.device import reconnect  # noqa: E402
from cryptobench.shared.device import adb as device_module  # noqa: E402
from cryptobench.shared.device import gradle_runner, timeouts  # noqa: E402
from testkit.fakes.gradle import fake_gradle
from cryptobench.stages.measurement.session import measure as measure_session  # noqa: E402

# the probe capture the phone reports: its runtime and providers
RUNTIME = {"model": "probed", "sdkInt": 36, "fingerprint": "a/b/c:16/X/1:user/release-keys"}
PROBE = {"schemaVersion": 1, "runtime": RUNTIME, "providers": [
    {"name": "first", "precedence": 1, "services": [{"type": "t", "algorithm": "a"}, {"type": "t", "algorithm": "b"}]},
    {"name": "second", "precedence": 2, "services": [{"type": "t", "algorithm": "a"}]},
    {"name": "empty", "precedence": 3, "services": []},
]}

OK = types.SimpleNamespace(returncode=0, stdout="", stderr="")
MISSING = types.SimpleNamespace(returncode=1, stdout="", stderr="not found")
CRASHED = "INSTRUMENTATION_RESULT: shortMsg=Process crashed.\nINSTRUMENTATION_CODE: 0\n"
SAMPLES = "cryptobench.samples"
NOT_PREPARED = "INSTRUMENTATION_STATUS: stack=java.lang.IllegalStateException: not_prepared: {0}\nTests run: {1},  Failures: {2}\n"
# what am instrument printed before the transport dropped, and what adb says while the device is gone
CUT = "INSTRUMENTATION_STATUS: numtests=1\nINSTRUMENTATION_STATUS_CODE: 1\n"
GONE = "adb: device unauthorized.\nThis adb server's $ADB_VENDOR_KEYS is not set\n"
CLOCKS = "for c in /sys"
# a launch without a case argument writes prepared.yaml where none is (DevicePlan); one of these classes given a case edits it
DEVICE_PLAN = ("CryptoBenchmark", "EnergyDryBenchmark")
MISSING_PLAN = "INSTRUMENTATION_STATUS: stack=java.lang.IllegalArgumentException: missing_file: {0}/prepared.yaml\nTests run: 1,  Failures: 1\n"
RESOLVED = "resolvedParameters"


def listed_entry(case):
    """PreparedDocument.listed: a case the listing wrote, not yet prepared."""
    return {"id": case, "type": "T", "algorithm": case, "provider": "P"}


def prepared_entry(case):
    """PreparedDocument.case: the entry a case's own process wrote once it prepared the case."""
    return listed_entry(case) | {RESOLVED: {"case": case}}


def listed(_repetition, cases):
    """A test plan's launch order: the cases as the device lists them."""
    return list(cases)


# a test plan's gate, retries and reconnect: no gate, no retry, no wait
UNGATED = {"gate": dynamic_temperature.Off(), "retries": 0, "reconnect": reconnect.Off()}


def jetpack_case(case, sleep=0, samples=1, run_ns=1e7):
    return {"name": f"measure[{case}]", "repeatIterations": 10, "warmupIterations": 100, "thermalThrottleSleepSeconds": sleep, "totalRunTimeNs": 10**9,
            "metrics": {"timeNs": {"minimum": run_ns, "maximum": run_ns, "median": run_ns, "coefficientOfVariation": 0.0, "runs": [run_ns] * samples}}}


class Phone(device_module.Device):
    """Knobs: cases it lists; crash and hang (cases whose launch crashes or times out); refuse {case: skipped.yaml record};
    thermal (dumpsys text, None unreadable, or a list read in turn, its last kept); sdk; run_ns (each sample's time: a short energy
    window); lost_at (case, polls, times): the transport drops inside that case's launch, adb get-state answers after polls, times over;
    stop_at {"launch": n, "boot": m}: KeyboardInterrupt once at the n-th case launch or boot_id() call (stop_off() disarms both and
    restarts the launch count, as a rerun after the stop needs); signal (name, case): that signal
    raised as the case launches; clock_fails: an exception every clocks read raises; convert_fails(words): ConvertKt fails;
    rails, idle_end and energy_fails {preflight|idle_end|window|close|joules: exception} for the Energy source: a failing step logs
    its line (joules writes its file too), then raises."""

    def __init__(self, folder, cases=("a", "b"), crash=(), hang=(), thermal=None, refuse=None, *, sdk=RUNTIME["sdkInt"], run_ns=1e7,
                 lost_at=None, stop_at=None, signal=None, clock_fails=None, convert_fails=None, rails=True, idle_end=True,
                 energy_fails=None):
        super().__init__(pathlib.Path(folder), False, False)
        self.files, self.media, self.data = "/plan", "/media", "/media/data.json"
        self.sdk, self.run_ns = sdk, run_ns
        self.jetpack_trace = str(device_module.paths.DeviceDirs(sdk).jetpack_trace)
        self.cases, self.crash, self.hang = list(cases), set(crash), set(hang)
        # case id -> the skipped.yaml record DevicePlan writes when its preparation refuses the case
        self.refuse, self.skips = dict(refuse or {}), []
        self.written, self.log, self.ran, self.arguments, self.converted = [], [], [], [], []
        self.thermal, self.boot, self.convert_fails = list(thermal) if isinstance(thermal, list) else thermal, "boot-1", convert_fails
        # the cryptobench.samples the last launch asked for; androidx gives exactly that many
        self.samples = 1
        self.lost_at, self.offline, self.polls, self.states = list(lost_at) if lost_at else None, False, 0, []
        self.stop_at, self.signal, self.clock_fails, self.launches, self.boots = dict(stop_at or {}), signal, clock_fails, 0, 0
        self.rails, self.idle_end_reads, self.energy_fails = rails, idle_end, dict(energy_fails or {})
        # prepared.yaml on the device, {id: entry} or None: a listing onto none writes it, a case's launch prepares its entry, a push replaces it
        self.plan = None

    def raw(self, *arguments, step="adb"):
        if self.lost_at is None:
            return super().raw(*arguments, step=step)
        if arguments[0] == "get-state":
            self.states.append(self.polls)
            if self.polls == 0:
                self.offline = False
                return types.SimpleNamespace(returncode=0, stdout="device\n", stderr="")
            self.polls -= 1
        return types.SimpleNamespace(returncode=1, stdout="", stderr=GONE)

    def serial(self):
        return os.environ.get("ANDROID_SERIAL") or "FAKE00000001"

    def run(self, *arguments, check=True):
        if self.offline:
            return device_module.Device.run(self, *arguments, check=check)
        if arguments[0] == "pull":
            return self.pulled(arguments[1], arguments[2], check)
        if arguments[0] == "shell":
            self.shell(arguments[1])
            return OK
        if arguments[0] == "push":
            self.pushed(*arguments[1:-1])
        self.log.append(f"adb {arguments[0]} " + " ".join(pathlib.Path(a).name for a in arguments[1:-1]))
        return OK

    def pulled(self, remote, local, check):
        if remote == self.data and self.written:
            self.log.append("pull data")
            pathlib.Path(local).write_text(json.dumps({"context": {"build": {"model": "fake"}},
                                                       "benchmarks": [jetpack_case(c, samples=self.samples, run_ns=self.run_ns)
                                                                      for c in self.written]}))
            return OK
        if remote.endswith("skipped.yaml") and self.skips:
            self.skipped_file(local)
            return OK
        if remote.endswith(device_module.paths.CPU_PINS):
            self.log.append("pull pins")
            return MISSING
            return OK
        if check:
            raise device_module.DeviceError(f"adb pull {remote}: not found")
        return MISSING

    def pull(self, remote, local):
        if self.offline:
            return device_module.Device.pull(self, remote, local)
        if remote != self.data:
            self.log.append(f"pull {pathlib.Path(remote).name}")
        if remote.endswith("prepared.yaml"):
            if self.plan is None:
                raise device_module.DeviceError(f"adb pull {remote}: remote object '{remote}' does not exist")
            pathlib.Path(local).write_text(yaml.safe_dump({"cases": list(self.plan.values())}, sort_keys=False))
        elif remote.endswith("skipped.yaml"):
            self.skipped_file(local)
        elif remote.endswith(device_module.paths.SCOPED_INTEROP):
            pathlib.Path(local).write_text("{}\n")
        elif remote == self.data:
            self.pulled(remote, local, True)

    def skipped_file(self, local):
        pathlib.Path(local).write_text(yaml.safe_dump({"schemaVersion": 2, "skipped": self.skips}))

    def pushed(self, *files):
        """adb push into the plan folder: a pushed prepared.yaml or skipped.yaml is the device's from then on."""
        for path in map(pathlib.Path, files):
            if path.name == "prepared.yaml":
                self.plan = {case["id"]: case for case in yaml.safe_load(path.read_text()).get("cases") or []}
            elif path.name == "skipped.yaml":
                self.skips = list(yaml.safe_load(path.read_text()).get("skipped") or [])

    def listing(self, cases=None):
        """RunnablePlan.listedOnDevice in a process without a case argument: prepared.yaml and skipped.yaml written afresh, every case
        listed, only where the host removed them; beside a plan already there the process adds to it."""
        if self.plan is None:
            self.plan, self.skips = {case: listed_entry(case) for case in (self.cases if cases is None else cases)}, []

    def prepared(self, case):
        """RunnablePlan.prepared: the case's entry replaced by its prepared one, or removed when its preparation is refused."""
        if case in self.plan:
            self.plan[case] = prepared_entry(case)
        if case in self.refuse:
            self.plan.pop(case, None)

    def shell(self, command):
        if self.offline:
            return device_module.Device.shell(self, command)
        if command.startswith(CLOCKS):
            if self.clock_fails is not None:
                raise self.clock_fails
            self.log.append("clocks")
        elif command.startswith("cmd package compile"):
            self.log.append("compile " + command.split()[-1].rsplit(".", 1)[-1])
            return "Success"
        elif command.startswith("dumpsys thermalservice"):
            self.log.append("thermal")
            reading = self.thermal
            if isinstance(reading, list):
                reading = reading.pop(0) if len(reading) > 1 else reading[0]
            if reading is None:
                raise device_module.DeviceError("adb shell dumpsys thermalservice: Can't find service")
            return reading
        elif command.startswith(f"rm -f {self.data}"):
            self.written = []
        elif command.startswith(f"rm -f {device_module.paths.DeviceDirs.TRACES}/"):
            self.log.append("trace removed")
        elif command.startswith("rm -f"):
            self.written = []
            if "skipped.yaml" in command:
                self.skips = []
            if "prepared.yaml" in command:
                self.plan = None
            self.log.append("clear")
        elif command == f"cat {device_module.paths.DeviceDirs.BOOT_ID}":
            return self.boot
        elif command.startswith("am force-stop"):
            self.log.append("force-stop")
        return ""

    def _stop(self, at, count):
        if self.stop_at.get(at) == count:
            del self.stop_at[at]
            raise KeyboardInterrupt()

    def stop_off(self):
        self.stop_at, self.launches = {}, 0

    def boot_id(self):
        self.boots += 1
        self._stop("boot", self.boots)
        return super().boot_id()

    def instrument(self, test_class, *arguments, step="instrument"):
        if self.offline:
            self.confirm_attached(GONE, ["shell", "am", "instrument"], f"am instrument {test_class}")
        if "log" not in arguments:
            self.launches += 1
            self._stop("launch", self.launches)
            if self.signal and self.signal[1] in arguments:
                signals.raise_signal(getattr(signals, self.signal[0]))
            if self.lost_at and self.lost_at[0] in arguments and self.lost_at[2] > 0:
                self.lost_at[2] -= 1
                self.offline, self.polls = True, self.lost_at[1]
                self.log.append(f"instrument {test_class} dropped")
                return CUT
        if "log" in arguments:
            self.listing()
            self.log.append(f"list {test_class}")
            return "".join(f"INSTRUMENTATION_STATUS: test=measure[{c}]\n" for c in self.cases) + "OK (0 tests)\n"
        named = arguments[arguments.index(case_isolation.CASE_ARGUMENT) + 1] if case_isolation.CASE_ARGUMENT in arguments else None
        if not named:
            self.listing()
        elif test_class in DEVICE_PLAN and self.plan is None:
            self.log.append(f"instrument {test_class} {named} without a plan")
            return MISSING_PLAN.format(self.files)
        self.log.append(f"instrument {test_class}" + (f" {named}" if named else ""))
        if test_class == "ScopedInterop":
            return "OK (1 test)\n"
        self.arguments.append(arguments)
        self.samples = int(arguments[arguments.index(SAMPLES) + 1]) if SAMPLES in arguments else 1
        wanted = named.split(",") if named else list(self.cases)
        self.ran.append((test_class, named))
        if test_class in DEVICE_PLAN:
            for case in wanted:
                self.prepared(case)
        if named in self.crash:
            return CRASHED
        refused = [c for c in wanted if c in self.refuse]
        if refused:
            self.skips += [self.refuse[c] for c in refused]
            self.written = [c for c in wanted if c not in self.refuse]
            return NOT_PREPARED.format(refused[0], len(wanted), len(refused))
        if named in self.hang:
            raise timeouts.expired(step, ["adb", "shell", "am", "instrument"])
        self.written = wanted
        return "OK (1 test)\n" if len(wanted) == 1 else f"OK ({len(wanted)} tests)\n"


class Energy:
    """A rails source whose window leaves an empty rails file and whose joules notes the rails files it is given (read); the phone's rails,
    idle_end and energy_fails knobs decide its answers."""

    def __init__(self, phone):
        self.phone, self.skins, self.written, self.read = phone, [], 0, []
        phone.energy = self

    def _fails(self, step):
        failure = self.phone.energy_fails.get(step)
        if failure is not None:
            raise failure

    def preflight(self, _session, discovery, _accept, held):
        self.phone.log.append("preflight")
        self._fails("preflight")
        self.skins.append(held(lambda: None))
        capability = discovery / "energy.yaml"
        capability.write_text(f"railsResponsive: {'true' if self.phone.rails else 'false'}\n")
        return capability

    def idle_end(self, _session, _discovery, held):
        if not self.phone.idle_end_reads:
            return False
        self.phone.log.append("idle end")
        self._fails("idle_end")
        self.skins.append(held(lambda: None))
        return True

    def window(self, _session, _folder, _captures, rails=None):
        if "window" in self.phone.energy_fails:
            self.phone.log.append("window refused")
            self._fails("window")

        @contextlib.contextmanager
        def around():
            self.phone.log.append("window open")
            yield
            self.phone.log.append("window close")
            self._fails("close")
            if rails is not None:
                rails.parent.mkdir(parents=True, exist_ok=True)
                rails.write_text("")
        return around()

    def joules(self, *paths, rails=()):
        self.phone.log.append("joules")
        self.read.append([path.name for path in rails])
        if paths and isinstance(paths[-1], pathlib.Path):
            self.written += 1
            paths[-1].write_text(json.dumps({"written": self.written}))
        self._fails("joules")


def converted(data, prepared):
    """JetpackResults.convert over the plan: (the ids given a row, the dropped lines); a case without its prepared entry is not_converted."""
    plan = {case["id"]: case for case in yaml.safe_load(pathlib.Path(prepared).read_text()).get("cases") or []}
    names, dropped = [], []
    for name in (b["name"][8:-1] for b in json.loads(pathlib.Path(data).read_text())["benchmarks"]):
        if name not in plan:
            dropped.append(f"not_in_plan: {name}")
        elif RESOLVED not in plan[name]:
            dropped.append(f"not_converted: {name}: missing_field: {RESOLVED} for {name}; prepared.yaml predates schemaVersion 2")
        else:
            names.append(name)
    return names, dropped


def fake_convert(phone, arguments, words, names):
    phone.log.append("convert")
    into = pathlib.Path(words[2])
    into.mkdir(parents=True, exist_ok=True)
    phone.converted.append(arguments)
    metric = {"ALLOCATION": "allocationCount"}.get(arguments.split("--metrics=TIME,")[-1].split()[0], None) if "--metrics=TIME," in arguments else None
    extra = {"energyJ": {"runs": [2.0]}} if len(words) > 3 and words[3].endswith("energy.json") else {metric: {"runs": [3.0]}} if metric else {}
    (into / "benchmark.json").write_text(json.dumps({"runtime": {}, "cases": [{"id": n, "metrics": {"timeNs": {"runs": [1.0]}, **extra}} for n in names]}))


def fake_merge_passes(phone, words):
    phone.log.append("merge passes")
    out, base = pathlib.Path(words[0]), json.loads(pathlib.Path(words[1]).read_text())
    for owned in words[2:]:
        key, path = owned.split("=", 1)
        cases = {c["id"]: c for c in json.loads(pathlib.Path(path).read_text())["cases"]}
        for case in base["cases"]:
            case["metrics"].pop(key, None)
            case["metrics"].update({key: cases[case["id"]]["metrics"][key]} if key in cases.get(case["id"], {}).get("metrics", {}) else {})
    out.mkdir(parents=True, exist_ok=True)
    (out / "benchmark.json").write_text(json.dumps(base))


def fake_merge_runs(phone, words):
    phone.log.append("merge")
    out, cases = pathlib.Path(words[0]), {}
    for path in words[1:]:
        for case in json.loads(pathlib.Path(path).read_text())["cases"]:
            kept = cases.setdefault(case["id"], {"id": case["id"], "metrics": {}})
            for metric, block in case["metrics"].items():
                kept["metrics"].setdefault(metric, {"runs": []})["runs"] += block["runs"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "benchmark.json").write_text(json.dumps({"runtime": {}, "cases": list(cases.values())}))


def fake_tools(monkeypatch, phone):
    """ConvertKt, MergePassesKt and MergeRunsKt: the same files as the real tools, from the fake data."""
    def convert(arguments, failed):
        words = arguments.split()
        if phone.convert_fails and phone.convert_fails(words):
            phone.log.append("convert failed")
            failed("nothing_converted: no benchmark gave a row")
            return []
        names, dropped = converted(words[0], words[1])
        gradle_runner.pass_on(dropped)
        if not names:
            phone.log.append("convert failed")
            failed(f"nothing_converted: no benchmark in {words[0]} gave a row")
            return []
        fake_convert(phone, arguments, words, names)
        return []
    fake_gradle(monkeypatch, ConvertKt=convert, MergePassesKt=lambda arguments: fake_merge_passes(phone, arguments.split()) or [],
                MergeRunsKt=lambda arguments: fake_merge_runs(phone, arguments.split()) or [])


class Recorded(measure_session.Hooks):
    """A session hook that logs every step to the phone's log and raises at the step and case named."""

    def __init__(self, phone, name, fails=None, case=None, error=RuntimeError):
        self.phone, self.name, self.fails, self.case, self.error = phone, name, fails, case, error

    def step(self, step, case=None):
        self.phone.log.append(f"{self.name}.{step}" + (f" {case}" if case else ""))
        if step == self.fails and case == self.case:
            raise self.error(f"{self.name} {step} broke")

    def before_process(self, process):
        self.step("before_process")

    def before_case(self, process, case):
        self.step("before_case", case)

    def after_case(self, process, case, failure):
        self.step("after_case", case)

    def after_process(self, process):
        self.step("after_process")

    def abandon(self, process):
        self.phone.log.append(f"{self.name}.abandon")


class ScriptedShell:
    """A device's shell and file calls only: answers {command prefix: text, exception or callable(command)}, the first match wins, ''
    otherwise; runs the same for run()'s joined argv, a text exiting 0 or a (returncode, text) pair, OK otherwise; every call recorded."""

    def __init__(self, answers=None, sdk=RUNTIME["sdkInt"], runs=None):
        self.answers, self.runs, self.calls, self.stopped = dict(answers or {}), dict(runs or {}), [], False
        dirs = device_module.paths.DeviceDirs(sdk)
        self.files, self.media, self.jetpack_trace = "/plan", "/media", str(dirs.jetpack_trace)

    def shell(self, command):
        self.calls.append(command)
        answer = next((a for prefix, a in self.answers.items() if command.startswith(prefix)), "")
        if isinstance(answer, BaseException):
            raise answer
        return answer(command) if callable(answer) else answer

    def run(self, *arguments, check=True):
        command = " ".join(map(str, arguments))
        self.calls.append(command)
        answer = next((a for prefix, a in self.runs.items() if command.startswith(prefix)), None)
        if isinstance(answer, BaseException):
            raise answer
        answer = answer(command) if callable(answer) else answer
        if answer is None:
            return OK
        code, out = answer if isinstance(answer, tuple) else (0, answer)
        return types.SimpleNamespace(returncode=code, stdout=out, stderr="")

    def pull(self, remote, _local):
        self.calls.append(f"pull {remote}")

    def force_stop(self):
        self.stopped = True
