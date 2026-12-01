"""dumpsys thermalservice as Android prints it: the HAL's current values first, the cached callback values when they are all there is."""
import pytest

from cryptobench.stages.measurement import thermal

CACHED_ONLY = """IsStatusOverride: false
Thermal Status: 0
Cached temperatures:
\tTemperature{mValue=33.25, mType=0, mName=cpu0, mStatus=0}
\tTemperature{mValue=-3.4028235E38, mType=3, mName=VIRTUAL-SKIN, mStatus=0}
\tTemperature{mValue=NaN, mType=1, mName=gpu, mStatus=0}
HAL Ready: false
"""
HAL = CACHED_ONLY.replace("HAL Ready: false\n", "HAL Ready: true\nCurrent temperatures from HAL:\n\tTemperature{mValue=36.0, mType=0, mName=cpu0, mStatus=0}\n")


@pytest.mark.parametrize("text, fields", [
    (HAL, {"sensors": {"cpu0": 36.0}, "status": 0, "source": "hal", "cpu": ("cpu0", 36.0)}),
    (CACHED_ONLY, {"sensors": {"cpu0": 33.25}, "source": "cached", "cpu": None}),
    ("Thermal Status: 2\n", {"sensors": None, "status": 2}),
], ids=["hal-wins-sentinels-no-reading", "only-cached-marked-cached", "no-sensor-null-with-a-reason"])
def test_parse(text, fields):
    reading = thermal.parse(text)
    assert {key: getattr(reading, key) for key in fields} == fields
    assert reading.sensors is not None or reading.reason.startswith("no_temperatures:")


HOT = thermal.Reading({"thb_hda": 54.0, "cpu7": 41.5, "VIRTUAL-SKIN": 30.0}, 0, "hal", types={"thb_hda": 2, "cpu7": 0, "VIRTUAL-SKIN": 3})
CPU_ONLY = thermal.Reading({"cpu7": 41.5}, 0, "hal", types={"cpu7": 0})


@pytest.mark.parametrize("before, after, line", [
    (HOT, HOT, "skin VIRTUAL-SKIN 30.0 C before, 30.0 C after; CPU 41.5 C before, 41.5 C after"),
    (CPU_ONLY, CPU_ONLY, "skin unavailable; CPU 41.5 C before, 41.5 C after"),
    (thermal.parse(CACHED_ONLY), HOT, None),
], ids=["skin-named-cpu-apart", "no-skin-unavailable", "a-cached-reading-gives-none"])
def test_extremes(before, after, line):
    assert thermal.extremes([before], [after], ("before", "after")) == line
