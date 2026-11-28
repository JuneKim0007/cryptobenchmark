"""Folders on an Android device, per API level; paired with DeviceDirectory.kt."""
from __future__ import annotations

from pathlib import PurePosixPath

PACKAGE = "io.github.junekim0007.cryptobench"
PLAN_DIRECTORY = "cryptobench"  # Folders.DEVICE_PLAN
SCOPE_KEYS = "scope-keys"  # Folders.SCOPE_KEYS
MEDIA_FROM_SDK = 29
# androidx.benchmark PerfettoHelper: unbundled tracebox below 29 writes its capture to SCRATCH
BUNDLED_PERFETTO_FROM_SDK = 29


class DeviceDirs:
    """Paths on the device stay POSIX whatever the host is."""

    PACKAGE, SCOPE_KEYS = PACKAGE, SCOPE_KEYS
    # where the shell user's perfetto may write
    TRACES = PurePosixPath("/data/misc/perfetto-traces")
    SCRATCH = PurePosixPath("/data/local/tmp")
    # androidx.benchmark ShellImpl's scripts and their _stderr and _stdin files, which it never removes
    JETPACK_SCRIPTS = "temporaryScript_*"
    BOOT_ID = PurePosixPath("/proc/sys/kernel/random/boot_id")
    # apexd's list of the APEX modules on the device, active and preinstalled; Android 11 and later
    APEX_INFO = PurePosixPath("/apex/apex-info-list.xml")

    def __init__(self, sdk: int):
        self.sdk = sdk

    @property
    def _app(self) -> PurePosixPath:
        return PurePosixPath(f"/sdcard/Android/{'media' if self.sdk >= MEDIA_FROM_SDK else 'data'}") / PACKAGE

    @property
    def plan(self) -> PurePosixPath:
        return (self._app if self.sdk >= MEDIA_FROM_SDK else self._app / "files") / PLAN_DIRECTORY

    @property
    def output(self) -> PurePosixPath:
        return self._app if self.sdk >= MEDIA_FROM_SDK else self._app / "cache"
    @property
    def benchmark_data(self) -> PurePosixPath:
        return self.output / f"{PACKAGE}-benchmarkData.json"

    @property
    def jetpack_trace(self) -> PurePosixPath:
        """androidx.benchmark's own capture; one that outlives its case keeps writing it."""
        return (self.TRACES if self.sdk >= BUNDLED_PERFETTO_FROM_SDK else self.SCRATCH) / "trace_output.pb"
