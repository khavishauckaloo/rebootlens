<h1 align="center">rebootlens</h1>

<p align="center"><i>What will be different, or broken, if you reboot this machine right now?</i></p>

<p align="center">
  <a href="https://github.com/khavishauckaloo/rebootlens/actions/workflows/ci.yml"><img src="https://github.com/khavishauckaloo/rebootlens/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/khavishauckaloo/rebootlens/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/platform-Linux-lightgrey" alt="Linux">
</p>

A read-only checker for Ubuntu and Debian with systemd. It compares what is running now with what
is configured to happen at the next boot and shows the evidence for each difference.

It never promises that a reboot is safe.

## Why it exists

A Linux machine can work today and come back different after a reboot. Common causes:

- a service was started by hand and never enabled
- a disk or swap file was mounted without an `/etc/fstab` entry
- a server was launched from an SSH session and is still holding a port
- a bad `fstab` line that nobody notices until the next boot fails

You usually find out after a power cut or a kernel update, weeks after making the change.
rebootlens lets you find them first.

## Is it ready to use?

You can use it before planned maintenance on Ubuntu 26.04 and 24.04. It only reads, and it shows the
evidence for every finding. It can still miss things, so check the list of what was not checked.

- Tested with reboot scenarios in Ubuntu 26.04 and 24.04 virtual machines, and run on an Ubuntu desktop laptop.
- Debian and Ubuntu 22.04 are not tested yet.
- Some problems are missed or wrongly reported; see [Known limits](#known-limits).
- Keep backups and console access for important servers.

## Usage

```bash
sudo apt install ./rebootlens_0.2.0_all.deb   # install
sudo rebootlens                               # run
rebootlens help                               # full guide
python3 -m rebootlens                         # from a checkout, no install
```

rebootlens answers one question: what will be different, or broken, if you
reboot this machine right now?

It compares what is running now with what is set up to happen at the next boot:
  services, sockets, timers and paths
  mounts, swap and /etc/fstab
  listening TCP and UDP ports, linked to the unit that holds them

It only reads. It never starts, stops, enables, mounts or edits anything.
Suggested fixes are printed for you to check and run yourself.

| Argument | What it does |
|---|---|
| `help`, `-h`, `--help` | Show the full guide |
| `--json` | Report as JSON (schema 2), including OK notes |
| `--tui` | Browse findings; arrows or `j`/`k`, `q` quits |
| `-v`, `--verbose` | Also show OK notes, desktop app ports and ignored items |
| `--ignore FILE` | Hide accepted findings; each line is `<id> <reason>` |
| `--save FILE` | Also save the collected data to a new, owner-only file |
| `--replay FILE` | Analyse saved data instead of this machine |
| `--version` | Show the version |

```text
verdicts, most important first:
  BOOT RISK        the next boot may be delayed, stop or go wrong: look first
  WILL NOT RETURN  there now, but nothing brings it back: fix it if you need it
  UNKNOWN          cannot be predicted: check it after rebooting
  OK               a note, such as "starts when first used" (only with --verbose)

each finding shows: what, evidence, why, a suggested fix, confidence and an id.
Ports held by desktop apps are summed up in one note and are not problems.
No findings does not mean a reboot is safe: read the "Not checked" line.

examples:
  sudo rebootlens                        full report (root sees more)
  sudo rebootlens -v                     include OK notes and ignored items
  sudo rebootlens --tui                  browse with arrows or j/k, q quits
  sudo rebootlens --json > report.json   for scripts
  sudo rebootlens --save snap.json       keep the raw data (will not overwrite)
  rebootlens --replay snap.json          analyse saved data
  sudo rebootlens --ignore ignore.txt    hide findings you accept

ignore file: one "<id> <reason>" per line; end an id with * to match a prefix.
  port:tcp:8080 test server, not needed after a reboot

exit codes:
  0  no problems found (OK notes and desktop apps do not count)
  1  at least one BOOT RISK, WILL NOT RETURN or UNKNOWN
  2  could not complete, or a usage error
```

## Checks

Services, sockets, timers and paths; mounts, swap and `/etc/fstab`; listening TCP and UDP ports,
linked to their unit. Every report lists what was **not** checked.

## Known limits

- It reimplements part of systemd's boot logic. It does not ask systemd to simulate a boot.
- `Condition*=` results at the next boot are not predicted.
- Dependency symlinks removed by hand without `daemon-reload` are not seen.
- Units started by scripts, programs or udev can be reported wrongly or as `UNKNOWN`.
- Mounts made by a service's own commands are reported as not returning.
- Only listening user services are examined, not other user units.
- It does not report units that will start at boot but are not running now.
- Debian and Ubuntu 22.04 are **untested**.

## Tests

Unit tests cover 100% of lines and branches in `rebootlens/`, and CI fails if that drops. They use
fake files and commands; the VM scenarios below check behaviour on real systems.

```bash
pip install pytest pytest-cov ruff mypy -e . && ruff check . && mypy rebootlens && pytest --cov
sudo harness/build-image.sh /tmp/vm resolute   # 26.04; use noble for 24.04
sudo python3 harness/run.py --vm-dir /tmp/vm --out /tmp/vm/out
python3 harness/report.py /tmp/vm/out
```

Each scenario boots a clean disk, plants one change, saves the prediction, reboots and compares what
disappeared. Results, including failures: [docs/results.md](docs/results.md).

## Fleet

`ansible-playbook -i hosts ansible/site.yml -e rebootlens_deb=$PWD/dist/rebootlens_0.2.0_all.deb`

## License

[MIT](LICENSE) © 2026 Khavish Auckaloo.
