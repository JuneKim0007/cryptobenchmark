# Devices

## Listing

`pipeline.py --devices`: `adb devices -l`, then `adb -s <serial> shell getprop` and `adb -s <serial> shell pm list features` per transport in state `device`; `lib/cryptobench/cryptobench/shared/device/probe.py`. Honours `ANDROID_ADB_SERVER_PORT`.

| column | holds |
|---|---|
| `key` | `emulator:<avd>` (`ro.boot.qemu.avd_name`, else `ro.kernel.qemu.avd_name`) on an emulator; else `ro.serialno` (a physical device, or an emulator naming no AVD such as Genymotion); the transport serial when neither can be trusted |
| `alias` | from `~/.config/cryptobench/devices.yaml` |
| `kind`, `model`, `api`, `connection` | `emulator` on the first of: serial prefix `emulator-`, `ro.boot.qemu` or `ro.kernel.qemu` `1`, `ro.hardware` `ranchu`, `goldfish` or `vbox86` (`KIND_SIGNALS`), else `physical`; `ro.product.model`; `ro.build.version.sdk`; `usb`, `tcp` or `emulator` |
| `form` | the first declared of `org.chromium.arc` `chromeos`, `android.software.leanback` `tv`, `android.hardware.type.watch` `wear`, `android.hardware.type.automotive` `auto`, `android.hardware.type.pc` `pc` (`FORMS`), else `phone` (a tablet too); a label, selection ignores it |
| `state` | `ready` or the code below |

| adb state or reading | code |
|---|---|
| `unauthorized`, `authorizing` | `device_unauthorized` |
| `offline`, `connecting`, or no answer to `getprop` | `device_offline` |
| `no permissions` | `device_no_permissions` |
| any other state, or `sys.boot_completed` not `1` | `device_not_booted` |
| `pm list features` fails, runs past its 30 s `features` ceiling or lists no `feature:` line, or another process holds the phone's lock (`locks/<serial>`, [results.md](results.md#device-folder)) so the call is not made | `form_unknown` note: form `-`, the row stays ready |
| `ro.serialno` blank or `unknown` with no AVD name, or one key on two ready transports | `unstable_id` note: keyed by the transport serial, never resumed |
| nothing listed | `warning: no_device: ...`, exit 0 |
| `adb devices -l` fails | `device_lost: ...` when adb names a lost transport, else `adb devices -l: <message>`; exit 1 |

Each reason and note follows the table as one line with its fix.

`~/.config/cryptobench/devices.yaml`: `schemaVersion: 1`, `aliases: {<alias>: <key>}`; absent is no aliases. An alias or key that is not non-blank text, or an alias with `:`, is `invalid_alias`; two aliases for one key `duplicate_alias`; another top key `unknown_keys`.

Known gaps: Cuttlefish, Waydroid, WSA and BlueStacks match no `KIND_SIGNALS` row and read `physical`.
