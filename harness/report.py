#!/usr/bin/env python3
"""Turn result.json files into the results table. --check fails on unexpected results."""

import json
import sys
from pathlib import Path

from scenarios import SCENARIOS

results = []
for name in SCENARIOS:
    path = Path(sys.argv[1], name, "result.json")
    results.append(
        json.loads(path.read_text())
        if path.exists()
        else {
            "name": name,
            "kind": SCENARIOS[name]["kind"],
            "about": SCENARIOS[name]["about"],
            "error": "not run",
        }
    )


def cell(items: list[str]) -> str:
    return ", ".join(f"`{i}`" for i in items) or "-"


print("| Scenario | Kind | Verdict on planted item | Result | Missed | False alarms |")
print("|---|---|---|---|---|---|")
for r in results:
    outcome = r.get("error") or ("pass" if r["pass"] else "**FAIL**")
    print(
        f"| {r['about']} (`{r['name']}`) | {r['kind']} | {r.get('verdict', '-')} | {outcome} "
        f"| {cell(r.get('missed', []))} | {cell(r.get('false_alarm', []))} |"
    )

ran = [r for r in results if "error" not in r]
print()
for label, key in (
    ("Disappeared and flagged", "correct"),
    ("Disappeared, flagged UNKNOWN", "unsure"),
    ("Missed", "missed"),
    ("False alarms", "false_alarm"),
    ("Flagged UNKNOWN but came back", "unknown_returned"),
):
    print(f"- {label}: {sum(len(r.get(key, [])) for r in ran)}")
print(f"- Scenarios passed: {sum(r['pass'] for r in ran)} of {len(results)}")

if "--check" in sys.argv:
    bad = [
        r["name"]
        for r in results
        if "error" in r or (r["kind"] != "hard" and not SCENARIOS[r["name"]].get("known_failure") and (not r["pass"] or r.get("missed")))
    ]
    sys.exit(f"unexpected results: {bad}" if bad else 0)
