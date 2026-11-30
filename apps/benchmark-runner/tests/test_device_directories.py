"""DeviceDirs per API level: from 29 the plan and output share the media folder and Jetpack's capture is in the perfetto folder; below, the plan
is in external files, output in external cache, the capture in the scratch folder."""
import pytest

from cryptobench.shared import paths

PACKAGE = paths.DeviceDirs.PACKAGE
MEDIA = (f"/sdcard/Android/media/{PACKAGE}/cryptobench", f"/sdcard/Android/media/{PACKAGE}", "/data/misc/perfetto-traces/trace_output.pb")
LEGACY = (f"/sdcard/Android/data/{PACKAGE}/files/cryptobench", f"/sdcard/Android/data/{PACKAGE}/cache", "/data/local/tmp/trace_output.pb")


@pytest.mark.parametrize("sdk, plan, output, capture", [(26, *LEGACY), (28, *LEGACY), (29, *MEDIA), (30, *MEDIA), (36, *MEDIA)],
                         ids=["api26-legacy", "api28-legacy", "api29-media", "api30-media", "api36-media"])
def test_device_dirs(sdk, plan, output, capture):
    dirs = paths.DeviceDirs(sdk)
    assert (str(dirs.plan), str(dirs.output), str(dirs.jetpack_trace)) == (plan, output, capture)
