# Reboot test results

## Ubuntu 26.04 LTS, 0.2.0
Kernel 7.0.0-14, QEMU software emulation. One full run of all 33 scenarios. Python 3.14.

| Scenario | Kind | Verdict on planted item | Result | Missed | False alarms |
|---|---|---|---|---|---|
| Untouched system (`clean`) | harmless | not flagged | pass | - | - |
| Started, never enabled (`manual-start`) | lost | WILL NOT RETURN | pass | - | - |
| Started and enabled (`enabled`) | harmless | not flagged | pass | - | - |
| Disabled service behind an enabled socket (`socket-activated`) | harmless | not flagged | pass | - | - |
| Socket started, not enabled (`socket-not-enabled`) | lost | WILL NOT RETURN | pass | - | - |
| Static unit pulled in by Wants= (`dependency-only`) | harmless | not flagged | pass | - | - |
| Static unit started by hand (`static-manual`) | lost | WILL NOT RETURN | pass | - | - |
| systemd-run unit with a port (`transient`) | lost | WILL NOT RETURN | pass | - | - |
| Enabled, running, then masked (`masked-running`) | lost | WILL NOT RETURN | pass | - | - |
| enable --runtime only (`enabled-runtime`) | lost | WILL NOT RETURN | pass | - | - |
| Unit file lives in /run (`unit-in-run`) | lost | WILL NOT RETURN | pass | - | - |
| Timer started only (`timer-not-enabled`) | lost | WILL NOT RETURN | pass | - | - |
| Enabled timer (`timer-enabled`) | harmless | not flagged | pass | - | - |
| Service behind an enabled path unit (`path-activated`) | harmless | not flagged | pass | - | - |
| Enabled unit that fails (`failed-enabled`) | risk | BOOT RISK | pass | - | - |
| tmpfs mounted by hand (`manual-tmpfs`) | lost | WILL NOT RETURN | pass | - | - |
| Disk mounted by hand (`manual-disk`) | lost | WILL NOT RETURN | pass | - | - |
| UUID entry with nofail (`fstab-nofail`) | harmless | not flagged | pass | - | - |
| Missing disk with nofail (`missing-nofail`) | harmless | not flagged | pass | - | - |
| Missing disk without nofail (`missing-required`) | risk | BOOT RISK | pass | - | - |
| Enabled .mount unit (`mount-unit`) | harmless | not flagged | pass | - | - |
| swapon by hand (`manual-swap`) | lost | WILL NOT RETURN | pass | - | - |
| Swap file listed in fstab (`fstab-swap`) | harmless | not flagged | pass | - | - |
| nohup server from a login session (`session-process`) | lost | WILL NOT RETURN | pass | - | - |
| User service, enabled, no lingering (`user-no-linger`) | lost | WILL NOT RETURN | pass | - | - |
| Lingering, service not enabled (`user-linger-disabled`) | lost | WILL NOT RETURN | pass | - | - |
| Lingering and enabled (`user-linger-enabled`) | harmless | not flagged | pass | - | - |
| Program in a user app scope (`user-scope-app`) | lost | WILL NOT RETURN | pass | - | - |
| fstab uses a /dev/disk/by-uuid path (`fstab-by-uuid-path`) | harmless | not flagged | pass | - | - |
| Service behind a device-wanted target (`device-target`) | hardware | UNKNOWN | pass | - | - |
| Wants symlink deleted, no daemon-reload (`symlink-removed`) | hard | none | **FAIL** | `service:app.service` | - |
| ConditionPathExists= on a file in /run (`condition-false`) | hard | none | **FAIL** | `service:app.service` | - |
| Enabled unit runs systemctl start (`started-by-script`) | harmless | WILL NOT RETURN | **FAIL** | - | `service:helper.service` |

- Disappeared and flagged: 20
- Disappeared, flagged UNKNOWN: 0
- Missed: 2
- False alarms: 1
- Flagged UNKNOWN but came back: 33
- Scenarios passed: 30 of 33

The three failures are the same known limits seen on 24.04, explained below. The clean VM run raised
no misses or false alarms. Debian and Ubuntu 22.04 were not tested.

## Ubuntu 24.04, 0.1.0
Ubuntu 24.04 (kernel 6.8.0-31, systemd 255) in QEMU software emulation. One full run of 30
scenarios on the 0.1.0 code. Each boots a clean disk, plants one change, predicts, reboots and
compares. Debian and Ubuntu 22.04 were not tested.

| Scenario | Kind | Verdict on planted item | Result | Missed | False alarms |
|---|---|---|---|---|---|
| Untouched system (`clean`) | harmless | not flagged | pass | - | - |
| Started, never enabled (`manual-start`) | lost | WILL NOT RETURN | pass | - | - |
| Started and enabled (`enabled`) | harmless | not flagged | pass | - | - |
| Disabled service behind an enabled socket (`socket-activated`) | harmless | not flagged | pass | - | - |
| Socket started, not enabled (`socket-not-enabled`) | lost | WILL NOT RETURN | pass | - | - |
| Static unit pulled in by Wants= (`dependency-only`) | harmless | not flagged | pass | - | - |
| Static unit started by hand (`static-manual`) | lost | WILL NOT RETURN | pass | - | - |
| systemd-run unit with a port (`transient`) | lost | WILL NOT RETURN | pass | - | - |
| Enabled, running, then masked (`masked-running`) | lost | WILL NOT RETURN | pass | - | - |
| enable --runtime only (`enabled-runtime`) | lost | WILL NOT RETURN | pass | - | - |
| Unit file lives in /run (`unit-in-run`) | lost | WILL NOT RETURN | pass | - | - |
| Timer started only (`timer-not-enabled`) | lost | WILL NOT RETURN | pass | - | - |
| Enabled timer (`timer-enabled`) | harmless | not flagged | pass | - | - |
| Service behind an enabled path unit (`path-activated`) | harmless | not flagged | pass | - | - |
| Enabled unit that fails (`failed-enabled`) | risk | BOOT RISK | pass | - | - |
| tmpfs mounted by hand (`manual-tmpfs`) | lost | WILL NOT RETURN | pass | - | - |
| Disk mounted by hand (`manual-disk`) | lost | WILL NOT RETURN | pass | - | - |
| UUID entry with nofail (`fstab-nofail`) | harmless | not flagged | pass | - | - |
| Missing disk with nofail (`missing-nofail`) | harmless | not flagged | pass | - | - |
| Missing disk without nofail (`missing-required`) | risk | BOOT RISK | pass | - | - |
| Enabled .mount unit (`mount-unit`) | harmless | not flagged | pass | - | - |
| swapon by hand (`manual-swap`) | lost | WILL NOT RETURN | pass | - | - |
| Swap file listed in fstab (`fstab-swap`) | harmless | not flagged | pass | - | - |
| nohup server from a login session (`session-process`) | lost | WILL NOT RETURN | pass | - | - |
| User service, enabled, no lingering (`user-no-linger`) | lost | WILL NOT RETURN | pass | - | - |
| Lingering, service not enabled (`user-linger-disabled`) | lost | WILL NOT RETURN | pass | - | - |
| Lingering and enabled (`user-linger-enabled`) | harmless | not flagged | pass | - | - |
| Wants symlink deleted, no daemon-reload (`symlink-removed`) | hard | none | **FAIL** | `service:app.service` | - |
| ConditionPathExists= on a file in /run (`condition-false`) | hard | none | **FAIL** | `service:app.service` | - |
| Enabled unit runs systemctl start (`started-by-script`) | harmless | WILL NOT RETURN | **FAIL** | - | `service:helper.service` |

- Disappeared and flagged: 19
- Disappeared, flagged UNKNOWN: 0
- Missed: 2
- False alarms: 1
- Flagged UNKNOWN but came back: 29
- Scenarios passed: 27 of 30

## The three failures
- `symlink-removed`: systemd still holds the old dependency in memory, and the tool trusts it.
- `condition-false`: the unit is reached at boot but its condition fails. Conditions are not predicted.
- `started-by-script`: a helper started by another unit's `ExecStart` is invisible in the graph.

## Noise
The 29 "flagged UNKNOWN but came back" are one unit, `systemd-rfkill.socket`, started by a device on
every scenario that rebooted normally. The test image's `/dev/vda` in fstab also gives one
`BOOT RISK` (unstable device name). So a clean test VM exits 1, not 0.

## Caveats
- The scenarios and the tool were written by the same author, so they share blind spots.
- `user-no-linger` was corrected during development: its first version let the port close before the
  checker ran.
- The test image was booted once before use, so first-boot-only units do not count as losses.

## 0.1.1: fixes from a real Ubuntu desktop
The table above is the 0.1.0 run. A run on a desktop laptop found problems the clean VM did not:
desktop app ports blamed on `user@.service`, `enable-linger` advice for desktop session services,
a static unit behind a device-wanted target reported as not returning, and a `/dev/disk/by-uuid`
fstab path reported as a different device.

Re-run on 0.1.1: `clean`, `fstab-nofail`, `user-no-linger`, `user-linger-disabled` and the new
`user-scope-app`, `fstab-by-uuid-path` and `device-target` all gave the expected verdict
(`device-target` is expected to be UNKNOWN). The other scenarios were not re-run. The desktop session
service fix is covered by a unit test only.

## 0.2.0: quieter output
OK notes are hidden unless `--verbose`; desktop app ports are one note. Re-run on 0.2.0: `clean`,
`user-scope-app`, `session-process` and `socket-activated`, all as expected. Other scenarios were not
re-run. Desktop app grouping is covered by unit tests only.
