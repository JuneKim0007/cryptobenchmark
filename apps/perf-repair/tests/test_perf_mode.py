import pytest

from perfrepair.dto.metrics import ENERGY, METRICS, TIME
from perfrepair.dto.perf_mode import ALL, GENERIC, KEYS, PerfMode


@pytest.mark.parametrize("spelling", [GENERIC, ALL])
def test_generic_is_the_plain_list_of_every_key_with_only_the_rule_differing(spelling):
    g = PerfMode.parse(spelling)
    listed = PerfMode.parse(list(KEYS))
    assert g.overall and not listed.overall and g.keys == listed.keys == KEYS
    assert g.metrics == listed.metrics == METRICS and g.required == () and listed.required == METRICS
    assert g.to_json() == GENERIC and PerfMode.parse(g.to_json()) == g and listed.to_json() == list(KEYS)
    assert g.views(TIME) == ("latency", "throughput")


def read(p):
    return {"keys": p.keys, "name": p.name, "overall": p.overall, "metrics": p.metrics, "views": p.views(TIME)}


# id, the mode -> what it reads as
@pytest.mark.parametrize("mode, reads", [
    pytest.param(lambda: PerfMode.union([PerfMode.parse(["energy"]), PerfMode.parse(["latency"])]),
                 {"keys": ("latency", "energy"), "name": "latency+energy", "overall": False, "metrics": (TIME, ENERGY), "views": ("latency",)},
                 id="the-union-of-several-apps-is-a-plain-list"),
    pytest.param(lambda: PerfMode.parse(["throughput", "energy", "latency"]),
                 {"keys": ("latency", "throughput", "energy"), "name": "latency+throughput+energy", "overall": False, "metrics": (TIME, ENERGY),
                  "views": ("latency", "throughput")}, id="selection-is-the-registry-metrics-whose-selects-match"),
    pytest.param(lambda: PerfMode.parse(["throughput"]),
                 {"keys": ("throughput",), "name": "throughput", "overall": False, "metrics": (TIME,), "views": ("throughput",)},
                 id="throughput-is-the-time-metric-shown-as-selected"),
    pytest.param(lambda: PerfMode.parse(["latency", "throughput"]),
                 {"keys": ("latency", "throughput"), "name": "latency+throughput", "overall": False, "metrics": (TIME,),
                  "views": ("latency", "throughput")}, id="latency-and-throughput-are-one-metric"),
    *(pytest.param(lambda text=text: PerfMode.parse(text), read(PerfMode(("latency", "energy"))), id=f"the-text-form-{text}")
      for text in ("energy,latency", "latency+energy")),
    *(pytest.param(lambda k=k: PerfMode.parse(PerfMode((k,)).name), read(PerfMode((k,))), id=f"the-name-{k}-parses-back") for k in KEYS),
])
def test_mode(mode, reads):
    assert read(mode()) == reads


@pytest.mark.parametrize("bad", ["battery", [], ["latency", "speed"], 3, None])
def test_anything_else_is_refused(bad):
    with pytest.raises(ValueError) as e:
        PerfMode.parse(bad)
    assert str(e.value) == f"perfMode {bad!r} is neither generic, all nor a non-empty list of {list(KEYS)}"
