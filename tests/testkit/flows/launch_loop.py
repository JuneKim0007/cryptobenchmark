"""One case's launches through launch.run_of_case, each launch's pulled file scripted: the driver of the retry and window rules."""
import json
import types

from cryptobench.stages.measurement.session import case_isolation, dynamic_temperature, launch, measure
from cryptobench.stages.measurement.validation.expectation import Expectation


def pulled_file(path, *, name="measure[a]", repeat=70_000, runs=(1600.0,) * 3, warmup=1000):
    """A pulled benchmarkData.json of one benchmark: repeat calls a sample, runs its sample times in ns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"benchmarks": [{"name": name, "repeatIterations": repeat, "warmupIterations": warmup,
                                                "metrics": {"timeNs": {"runs": list(runs)}}}]}))
    return path


def launch_loop(monkeypatch, unit, attempts, *, into=None, retries=0, sizing=None, arguments=(), expectation=Expectation(None, None),
                repetition=1, retried=False, gate=None, hooks=(), back=lambda *_a: None):
    """attempts: per launch, a callable(pulled path) that writes what the device gave and returns launch_case's answer (None, or a
    failure). into is the process folder (unit/benchmark by default); retried gives the plan the skip-record read and reconnect a failed launch's retry and a lost device ask for, back its wait. Returns outcome (None or the case failure), asked (each launch's
    arguments), process and the plan. gate is the plan's gate (Off by default), hooks the case hooks around each launch."""
    into = into or unit / "benchmark"
    pulled, asked, left = into / "cases/a.json", [], list(attempts)
    pulled.parent.mkdir(parents=True, exist_ok=True)

    def launched(_device, _class, launch_arguments, _case, file):
        asked.append(launch_arguments)
        return left.pop(0)(file)
    monkeypatch.setattr(case_isolation, "launch_case", launched)
    plan = types.SimpleNamespace(gate=gate or dynamic_temperature.Off(), retries=retries, test_class="T", arguments=tuple(arguments), sizing=sizing,
                                 unit=unit, expectation=expectation)
    if retried:
        plan.refused, plan.reconnect = (lambda _case: None), types.SimpleNamespace(retried=lambda step, _what: step(), back=back)
    process = measure.Process(repetition, into)
    outcome = launch.run_of_case(None, plan, process, "a", list(hooks), pulled)
    return types.SimpleNamespace(outcome=outcome, asked=asked, process=process, plan=plan)
