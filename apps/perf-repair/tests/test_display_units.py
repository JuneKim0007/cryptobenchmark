import pytest

from cryptobench.shared.stats.units import DisplayUnits, number


def test_a_manifest_without_units_reads_the_defaults():
    assert DisplayUnits.parse(None) == DisplayUnits("ms", "MB/s")


@pytest.mark.parametrize("bad", [{"latency": "s"}, {"throughput": "GB/s"}, {"time": "ms"}, "ms"])
def test_a_bad_unit_is_refused(bad):
    with pytest.raises(ValueError) as e:
        DisplayUnits.parse(bad)
    assert str(e.value) == f"invalid: manifest units {bad!r}, latency one of ['ms', 'us', 'ns'], throughput one of ['MB/s', 'MiB/s', 'ops/s']"


def test_a_sub_millisecond_time_keeps_its_significant_figures_and_mb_needs_an_input_size():
    units = DisplayUnits()
    assert number(units.latency_of(662)) == "0.000662" and number(units.latency_of(2_500_000)) == "2.5"
    assert units.throughput_of(1000, None) is None and units.throughput_of(1000, 1024) == 1024.0
    assert DisplayUnits("ns", "ops/s").throughput_of(1000, None) == 1e6
    assert DisplayUnits("ns", "MiB/s").throughput_of(1000, 2 ** 20) == 1e6
