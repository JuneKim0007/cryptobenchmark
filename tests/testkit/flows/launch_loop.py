"""One case's launches through launch.run_of_case, each launch's pulled file scripted: the driver of the retry and window rules."""
import types

from cryptobench.stages.measurement.session import case_isolation, dynamic_temperature, launch, measure
from cryptobench.stages.measurement.validation.expectation import Expectation


def launch_loop(monkeypatch, unit, attempts, *, into=None, retries=0, sizing=None, arguments=(), expectation=Expectation(None, None),
                repetition=1):
    """attempts: per launch, a callable(pulled path) that writes what the device gave. into is the process folder (unit/benchmark by
    default); returns outcome (None or the case failure), asked (each launch's arguments), process and the plan."""
    into = into or unit / "benchmark"
    pulled, asked, left = into / "cases/a.json", [], list(attempts)
    pulled.parent.mkdir(parents=True, exist_ok=True)

    def launched(_device, _class, launch_arguments, _case, file):
        asked.append(launch_arguments)
        left.pop(0)(file)
    monkeypatch.setattr(case_isolation, "launch_case", launched)
    plan = types.SimpleNamespace(gate=dynamic_temperature.Off(), retries=retries, test_class="T", arguments=tuple(arguments), sizing=sizing,
                                 unit=unit, expectation=expectation)
    process = measure.Process(repetition, into)
    outcome = launch.run_of_case(None, plan, process, "a", [], pulled)
    return types.SimpleNamespace(outcome=outcome, asked=asked, process=process, plan=plan)
