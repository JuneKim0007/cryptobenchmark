# Devices

## Listing

`pipeline.py --devices`: `adb devices -l`, then `adb -s <serial> shell getprop` and `adb -s <serial> shell pm list features` per transport in state `device`; `lib/cryptobench/cryptobench/shared/device/attached.py`. Honours `ANDROID_ADB_SERVER_PORT`.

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
| `ro.serialno` blank or `unknown` with no AVD name, or one key on two ready transports | `unstable_id` note: keyed by the transport serial |
| nothing listed | `warning: no_device: ...`, exit 0 |
| `adb devices -l` fails | `device_lost: ...` when adb names a lost transport, else `adb devices -l: <message>`; exit 1 |

Each reason and note follows the table as one line with its fix.

`~/.config/cryptobench/devices.yaml`: `schemaVersion: 1`, `aliases: {<alias>: <key>}`; absent is no aliases. An alias or key that is not non-blank text, or an alias with `:`, is `invalid_alias`; two aliases for one key `duplicate_alias`; another top key `unknown_keys`.

Known gaps: Cuttlefish, Waydroid, WSA and BlueStacks match no `KIND_SIGNALS` row and read `physical`.

## State

`lib/cryptobench/cryptobench/shared/device/state.py` reads the phone (one `adb shell`: airplane mode, battery level and status, AC power, brightness and its mode, stay awake, screen wakefulness, the app's pid, `/data` free, started perfetto sessions) and the results disk's free space, before a measuring run, right after the plan push's `clear_outputs` stops stale captures (a host run first thing), and after its last pass; it only reads. A host run reads the disk only.

- Every check is recorded: one `device_state: before|after: <check> <reading>, ...` line and the manifest's `deviceState` (`before`, `after`, `rules`, `energySource` after an energy run).
- A check is judged only when the run's `deviceState` (global.yaml, [config.md](../apps/benchmark/modules/config/docs/config.md#globalyaml)) names it; the repo holds no threshold.
- `refuse` before the run stops it with the check's code and exit 69, its readings kept in the partial manifest; after the run it is a warning, as `warn` always is; `record` only records.
- A configured check with no reading is `device_state_unknown: <when>: <check>: no reading` and never a violation; an after read that fails (a lost device or another adb error) is `device_state_unknown: after: <reason>` and the run's exit is unchanged.

