"""The pass every other merges into: timing when present, else the single pass itself."""
from unittest import mock

import pytest

from cryptobench.stages.measurement.session import passes


@pytest.mark.parametrize("names, base", [(["energy", "timing"], "timing/benchmark.json"), (["energy"], "energy/benchmark.json")],
                         ids=["timing-when-present", "a-single-energy-pass-itself"])
def test_merge_base(tmp_path, names, base):
    results = {passes.Pass(name, 5, ("TIME",), between_samples="gcAndFinalizers"): (tmp_path / name / "benchmark.json", []) for name in names}
    with mock.patch.object(passes.gradle_runner, "run") as run:
        passes.merged(results, tmp_path, 1, mock.Mock(stacktrace=False, stream=False))
    assert run.call_args.args[0].split()[1].endswith(base)
