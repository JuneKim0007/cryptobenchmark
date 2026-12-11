"""What a run of one pass promised, from the run record's run block (effective.yaml's run: as measured), never the live config."""
import dataclasses

from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.settings import energy_capture
from cryptobench.stages.measurement.session.passes import PASS_ROWS


@dataclasses.dataclass(frozen=True)
class Expectation:
    """name: the pass, None the single pass; samples: the pass's per case, None leaves each case its own harness.iterations;
    min_window: the energy pass's minWindowSeconds."""
    name: str | None
    samples: int | None
    min_window: int | None = None
    # case -> harness.iterations of the run's prepared.yaml; read once the process pulled its plan
    iterations: dict = dataclasses.field(default_factory=dict)
    # prepared.yaml's case ids in its order, and those it gives an energy capture
    cases: tuple = ()
    captured: frozenset = frozenset()
    # why prepared.yaml cannot be read (missing_file, a parse error); None once it was
    unread: str | None = None

    @property
    def captures(self):
        """The pass keeps the run's energy capture (PASS_ROWS)."""
        return PASS_ROWS[self.name].keeps_capture

    def samples_of(self, case, asked=None):
        """asked: the count a relaunch ran with; None when nothing says how many."""
        return asked or self.samples or self.iterations.get(case)

    def planned(self, prepared):
        """With prepared.yaml's cases, the ones it captures energy of and, when the pass sets no samples, each case's iterations; a plan that
        cannot be read is unread, never an empty one."""
        try:
            document = read_yaml(prepared)
        except InputError as error:
            return dataclasses.replace(self, unread=str(error))
        cases, default = document.get("cases") or [], energy_capture.capture(document.get("run"))
        iterations = self.iterations if self.samples is not None else {
            case["id"]: case["harness"]["iterations"] for case in cases if isinstance(case.get("harness"), dict) and case["harness"].get("iterations")}
        return dataclasses.replace(self, iterations=iterations, cases=tuple(case["id"] for case in cases),
                                   captured=frozenset(case["id"] for case in cases if energy_capture.capture(case, default) != "none"))


def of(run, name):
    """run: the run record's run block; name: the pass, None for the single pass."""
    if name is None:
        return Expectation(None, None)
    one = run["passes"][name]
    return Expectation(name, int(one["samples"]), one.get("minWindowSeconds"))
