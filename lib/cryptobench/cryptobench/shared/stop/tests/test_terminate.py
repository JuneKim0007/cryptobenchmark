"""A stop code decided: decided follows the installed reader, else the default; halt_of hands back a fixed stop's Halt and refuses any other code; terminate under a policy warns in one line or halts."""
import pytest

from cryptobench.shared.errors import policy
from cryptobench.shared.errors.glossary import STOP
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.stop.codes import CODES, CODES_LIST
from cryptobench.shared.stop.terminate import decided, halt_of, terminate

FIXED = next(c for c in CODES_LIST if c.fixed and c.action == STOP)
OTHER = next(c for c in CODES_LIST if not c.fixed)
WHERE = {"stage": "device", "step": "s"}
LINE = f"warning: P: not_on_device: P is not on the device; next: {CODES['not_on_device'].next}\n"


@pytest.mark.parametrize("decide, code, chosen, outcome, out", [
    (halt_of, FIXED.code, None, (FIXED.code, FIXED.next), ""),
    (halt_of, OTHER.code, None, ValueError, ""),
    (terminate, "not_on_device", "warn", "warn", LINE),
    (terminate, "not_on_device", "stop", Halt, ""),
], ids=["halt_of-fixed", "halt_of-other-refused", "policy-warn-one-line", "policy-stop-halts"])
def test_terminate(decide, code, chosen, outcome, out, capsys):
    policy.install(lambda _code: chosen)
    try:
        if isinstance(outcome, type):
            with pytest.raises(outcome):
                decide(code, "P is not on the device", item="P", **WHERE)
        else:
            found = decide(code, "P is not on the device", item="P", **WHERE)
            assert ((found.code, found.next_step) if isinstance(found, Halt) else found) == outcome
    finally:
        policy.reset()
    assert capsys.readouterr() == (out, "")


@pytest.mark.parametrize("installed, chosen", [(None, CODES["not_on_device"].action), ("stop", "stop"), ("warn", "warn")],
                         ids=["default", "set-to-stop", "set-to-warn"])
def test_decided(installed, chosen):
    policy.install(lambda _code: installed)
    try:
        assert decided("not_on_device") == chosen
    finally:
        policy.reset()
