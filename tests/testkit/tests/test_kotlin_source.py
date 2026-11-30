import pytest

from cryptobench.stages.measurement.session import passes
from testkit.kotlin_source import kotlin_source, kotlin_value


@pytest.mark.parametrize("name", ["PASS_ARGUMENT", "cryptobench.stages.measurement.session.passes.PASS_ARGUMENT"])
def test_a_mirror_is_read_by_its_python_name(name):
    assert "const val PASS" in kotlin_source(name) and kotlin_value(name) == (passes.PASS_ARGUMENT,)


def test_a_name_no_row_mirrors_is_refused():
    with pytest.raises(AssertionError, match="0 MIRRORS rows"):
        kotlin_source("NOT_MIRRORED")
