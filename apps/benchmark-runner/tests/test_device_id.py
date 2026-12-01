"""device_id(): real runtime blocks keep their ids; only the build identity is hashed; absent or unusable fields are refused, never invented."""
import pytest

from cryptobench.shared.device.identity import DeviceIdError, device_id

# Real block of a capture taken before the identity fields existed.
OLD_HOST = {"model": "", "manufacturer": "", "hardware": "", "sdkInt": 0, "release": "", "javaVersion": "25.0.3", "defaultKeySizeProperty": ""}
HOST = dict(OLD_HOST, fingerprint="", javaVendor="Eclipse Adoptium", javaRuntimeVersion="25.0.3+9-LTS", osName="Mac OS X", osArch="aarch64")
ANDROID = {"model": "Pixel 9", "manufacturer": "Google", "hardware": "zuma", "sdkInt": 36, "release": "16", "javaVersion": "0",
           "fingerprint": "google/tokay/tokay:16/BP3A.250905.014/13718934:user/release-keys"}
EMULATOR = {"model": "sdk_gphone_arm64", "manufacturer": "Google", "hardware": "ranchu", "sdkInt": 30, "release": "11", "javaVersion": "0",
            "defaultKeySizeProperty": "", "fingerprint": "google/sdk_gphone_arm64/emulator_arm64:11/RSR1.240422.006/12134477:userdebug/dev-keys",
            "javaVendor": "The Android Project", "javaRuntimeVersion": "0.9", "osName": "Linux", "osArch": "aarch64"}
SAME, DIFFERS = "same id as its base", "another id than its base"


# Real blocks and ids from discovery runs; an id changing here orphans results.
@pytest.mark.parametrize("runtime, base, expected", [
    (EMULATOR, None, "sdk-gphone-arm64-api30-841c21cf"),
    (HOST, None, "host-mac-os-x-aarch64-jdk25-598f8c72"),
    (dict(HOST, javaVersion="17.0.20.1", javaRuntimeVersion="17.0.20.1+1"), None, "host-mac-os-x-aarch64-jdk17-98b06548"),
    (dict(ANDROID, fingerprint=ANDROID["fingerprint"].replace("13718934", "13718935")), ANDROID, DIFFERS),
    (dict(HOST, javaVendor="Other"), HOST, DIFFERS),
    (dict(HOST, javaRuntimeVersion="25.0.3+10-LTS"), HOST, DIFFERS),
    (dict(ANDROID, hardware="other", manufacturer="other", javaVersion="1"), ANDROID, SAME),
    (dict(HOST, osArch="x86_64"), HOST, DIFFERS),
    (OLD_HOST, None, DeviceIdError("device_id_fields_missing: runtime lacks osName, osArch, javaVendor, javaRuntimeVersion;")),
    ({k: v for k, v in ANDROID.items() if k != "fingerprint"}, None, DeviceIdError("device_id_fields_missing: runtime lacks fingerprint;")),
    (dict(ANDROID, model=""), None, DeviceIdError("device_id_fields_missing: runtime lacks model;")),
    ({}, None, DeviceIdError("device_id_fields_missing: runtime lacks osName, osArch, javaVersion, javaVendor, javaRuntimeVersion;")),
    (dict(ANDROID, model="+++"), None, DeviceIdError("device_id_empty_slug")),
    (dict(HOST, javaVersion="unknown"), None, DeviceIdError("device_id_bad_java_version")),
    (dict(ANDROID, sdkInt="x"), None, DeviceIdError("device_id_bad_sdk")),
], ids=["emulator-api30", "host-jdk25", "host-jdk17", "os-update-differs", "vendor-differs", "runtime-version-differs", "hardware-not-hashed",
        "os-arch-differs", "missing-old-host", "missing-fingerprint", "missing-model", "missing-all", "empty-slug", "bad-java", "bad-sdk"])
def test_device_id(runtime, base, expected):
    if isinstance(expected, DeviceIdError):
        with pytest.raises(DeviceIdError) as refused:
            device_id(runtime)
        assert str(refused.value).startswith(str(expected))
    elif base is not None:
        assert (device_id(runtime) == device_id(base)) == (expected == SAME)
    else:
        assert device_id(runtime) == expected
