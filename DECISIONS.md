# Decisions

## 1. Why is "not enabled" not enough to say a unit will not return?

A disabled unit can still start at boot. Another unit can want or require it, a socket, timer or path
can trigger it, or D-Bus can activate it. Checking `is-enabled` alone would give many wrong warnings,
so the tool walks the dependencies from the default target instead.

## 2. Why are the rules separate from the collectors?

The collectors read the machine into a `Snapshot` and the rules only look at that. The rules can
be tested with made-up data, without root, and a saved snapshot can be replayed later. It also keeps every command
that touches the system in one file, which is easy to check.

## 3. Why can `systemctl show` disagree with the files on disk, and what does that cost us?

`systemctl show` describes what systemd has in memory. The next boot reads the files on disk. If
someone changes a file and skips `daemon-reload`, the two differ. The tool flags units that need a
reload, but misses a dependency link deleted by hand. The trade-off is worth it because systemd
handles aliases and drop-ins.

## 4. Why is a device-wanted unit UNKNOWN instead of WILL NOT RETURN?

It depends on the hardware showing up, which can't be known in advance. An earlier version said such
a unit would not return, and that was wrong on a real laptop.

## 5. Why does the tool never say a reboot is safe?

The tool only checks part of what a reboot depends on. The firewall, bootloader, initramfs and network settings are left out,
`Condition*=` results are not predicted, and it can't tell whether a service will start properly. No
findings only means nothing was found in what was checked.
