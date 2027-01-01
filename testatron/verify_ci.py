"""Check the promised CI coverage independently of Testatron's case selector."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path

from comparatron import require
from regression import MISSIONS, inventory


def verify(summary, profile):
    missions = {"mission_tests/" + name for name in MISSIONS}
    references = inventory() if profile == "full" else {}
    repeats = 1 if profile == "full" else 3
    expected = Counter((case, index) for case in missions | references.keys()
                       for index in range(1, repeats + 1))
    rows = summary["results"]
    actual = Counter((r["case"], r["repeat"]) for r in rows)
    require(actual == expected, f"Missing runs {expected - actual}, extra runs {actual - expected}")
    require(summary["legacy"] is False and summary["counts"]["failed"] == 0, "Unsuccessful suite")
    for row in rows:
        case = row["case"]
        require(row["returncode"] == 0, f"{case} exited unsuccessfully")
        if case in missions:
            require(row["status"] == "passed" and row["feasible"] is True
                    and all(k in row for k in ("position_km", "velocity_km_s", "mass_kg")),
                    f"{case} missing successful trajectory closure")
        else:
            require(row["status"] in ("passed", "known_difference") and "nasa_differences" in row
                    and row["feasible"] is references[case]["feasible"], f"{case} failed replay")
    message = f"**Testatron** ran {len(missions) * repeats} successful mission checks."
    if references:
        known = sum(r["status"] == "known_difference" for r in rows)
        message += f" Checked {len(references)} NASA replays. {known} cases have documented differences."
    return message + " No unexpected failures."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("full", "missions"))
    parser.add_argument("summary", type=Path)
    args = parser.parse_args()
    message = verify(json.loads(args.summary.read_text(encoding="utf-8")), args.profile)
    print(message)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(message, file=out)
