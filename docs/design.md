# Design

Three layers: collectors (`collect.py`) read the system into a `Snapshot`; rules (`rules/`) are
functions from a snapshot to findings; output (`output.py`, `tui.py`) renders them. A saved snapshot
replays without a live system.

## Unit prediction
1. Walk `Wants=`, `Requires=`, `BindsTo=`, `Upholds=` from the default target.
2. Skip units that vanish at boot (transient, under /run, masked) and edges found only in /run.
3. Add units triggered by a reached socket, timer or path, or activated by D-Bus, until no change.
4. A running unit not found this way will not return. A device-wanted one is UNKNOWN.

## Choices
- Standard library only at runtime.
- `systemctl show` rather than parsing unit files: systemd resolves aliases and drop-ins.
  The cost: it describes the loaded graph, which can differ from disk.
- `ss -e` gives each socket's cgroup without root, so ports link to units unprivileged.
- fstab passwords are redacted at collection; command lines and environments are never read.
