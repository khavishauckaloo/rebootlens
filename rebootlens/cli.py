"""Command line. Exit codes: 0 no findings, 1 findings, 2 could not complete."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, engine, output
from .collect import collect
from .model import Snapshot

DESCRIPTION = """\
rebootlens answers one question: what will be different, or broken, if you
reboot this machine right now?

It compares what is running now with what is set up to happen at the next boot:
  services, sockets, timers and paths
  mounts, swap and /etc/fstab
  listening TCP and UDP ports, linked to the unit that holds them

It only reads. It never starts, stops, enables, mounts or edits anything.
Suggested fixes are printed for you to check and run yourself.
"""

GUIDE = """\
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
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rebootlens",
        description=DESCRIPTION,
        epilog=GUIDE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "command", nargs="?", choices=["help"], metavar="help", help="show this help (same as --help)"
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON, including OK notes")
    parser.add_argument("--tui", action="store_true", help="browse findings interactively")
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="also show OK notes, desktop app ports and ignored items"
    )
    parser.add_argument("--ignore", metavar="FILE", help="hide accepted findings listed in FILE")
    parser.add_argument(
        "--save", metavar="FILE", help="also save the collected data to a new FILE (owner-only)"
    )
    parser.add_argument("--replay", metavar="FILE", help="analyse a saved FILE instead of this machine")
    parser.add_argument("--version", action="version", version=__version__, help="show the version")
    args = parser.parse_args(argv)
    if args.command == "help":
        parser.print_help()
        return 0
    try:
        rules = engine.parse_ignore(Path(args.ignore).read_text()) if args.ignore else []
        if args.replay:
            snap = Snapshot.from_dict(json.loads(Path(args.replay).read_text()))
        else:
            snap = collect()
        if args.save:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            with os.fdopen(os.open(args.save, flags, 0o600), "w") as handle:
                json.dump(snap.to_dict(), handle)
        report = engine.analyse(snap, rules)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"rebootlens: {output.safe(str(exc))}", file=sys.stderr)
        return 2
    if args.tui:
        from . import tui

        tui.run(report, args.verbose)
    else:
        sys.stdout.write(output.as_json(report) if args.json else output.human(report, args.verbose))
    return report.exit_code
