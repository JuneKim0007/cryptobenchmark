"""adb rows a session resolves against: a ready phone, an AVD emulator, an unauthorized phone, an old phone without a stable serial, a TV."""
from cryptobench.shared.device.attached import DeviceRow

PIXEL = DeviceRow("56301AAAA00001", "56301AAAA00001", "device", "physical", "Pixel 10", 37, "usb")
EMU = DeviceRow("emulator:cb-api33", "emulator-5554", "device", "emulator", "sdk", 33, "emulator")
SAMSUNG = DeviceRow("R58N00000001", "R58N00000001", "unauthorized", connection="usb", reason="device_unauthorized: R58N00000001 is unauthorized; unlock it")
OLD = DeviceRow("HT0000000002", "HT0000000002", "device", "physical", "Old", 26, "usb", note="unstable_id: HT0000000002: ro.serialno is unknown")
TV = DeviceRow("TV0000000003", "TV0000000003", "device", "physical", "Box", 30, "usb", form="tv")
