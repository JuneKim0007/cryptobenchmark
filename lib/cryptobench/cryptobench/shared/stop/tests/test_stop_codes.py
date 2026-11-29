"""cryptobench.shared.stop: the code table from the glossary, halt_of on a fixed stop only, and the line terminate gives a warning or skip."""
import pytest

from cryptobench.shared.errors.glossary import STOP
from cryptobench.shared.stop.codes import CODES, CODES_LIST
from cryptobench.shared.stop.terminate import halt_of


def test_each_code_is_in_the_table_once_with_a_next_step():
    assert len(CODES) == len(CODES_LIST) and all(c.next and c.action in c.allowed or c.fixed for c in CODES_LIST)


def test_halt_of_hands_back_a_fixed_stop_and_refuses_any_other_code():
    fixed = next(c for c in CODES_LIST if c.fixed and c.action == STOP)
    other = next(c for c in CODES_LIST if not c.fixed)
    halt = halt_of(fixed.code, "d", stage="s", step="t")
    assert halt.code == fixed.code and halt.next_step == fixed.next
    with pytest.raises(ValueError):
        halt_of(other.code, "d", stage="s", step="t")


def test_a_warning_or_skip_is_one_warn_line_and_a_stop_is_left_to_its_error_line(capsys):
    from cryptobench.shared.errors import policy
    from cryptobench.shared.errors.halt import Halt
    from cryptobench.shared.stop.terminate import terminate
    try:
        policy.install(lambda code: "warn")
        assert terminate("not_on_device", "P is not on the device", stage="device", step="s", item="P") == "warn"
        policy.install(lambda code: "stop")
        with pytest.raises(Halt):
            terminate("not_on_device", "P is not on the device", stage="device", step="s", item="P")
    finally:
        policy.reset()
    assert capsys.readouterr() == (f"warning: P: not_on_device: P is not on the device; next: {CODES['not_on_device'].next}\n", "")
