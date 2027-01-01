"""Run the public EMTG regression suites or compare user-supplied cases."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

from comparatron import require
from test_selection import SMOKE_TEST_CASES, make_tests_list
from options_preparation import apply_test_options_overrides

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TESTS = HERE / "tests"


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-e", "--emtg", type=Path, default=ROOT / "bin" / "EMTGv9.exe")
    parser.add_argument("-p", "--pyemtg", type=Path, default=ROOT / "PyEMTG")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("-m", "--mission", action="store_true", help="Three independent mission checks")
    selection.add_argument("--nasa", action="store_true", help="Replay all 137 NASA decision vectors")
    selection.add_argument("-a", "--all", action="store_true", help="Missions and NASA replays (default)")
    selection.add_argument("-u", "--unit", action="store_true", help="Alias for --all")
    selection.add_argument("--smoke", action="store_true", help="16 fast NASA replays")
    selection.add_argument("-c", "--cases", nargs="+", help="Case stems or paths")
    selection.add_argument("-f", "--folders", nargs="+", help="Folders under testatron/tests")
    selection.add_argument("--failure", type=Path, help="Previous run folder containing failed_tests.csv")
    parser.add_argument("--output", type=Path, help="New output directory (must not exist)")
    parser.add_argument("--timeout", type=int, default=90, help="Wall seconds per process")
    parser.add_argument("--baseline", type=Path, help="Prior summary.json for median timing and iteration ratios")
    parser.add_argument("--repeat", type=int, default=1, help="Repeat each case for timing and convergence")
    parser.add_argument("--strict-nasa", action="store_true", help="Fail even on documented historical differences")
    legacy = parser.add_argument_group("Original options and PyEMTG Comparatron (custom cases)")
    legacy.add_argument("--legacy", action="store_true", help="Run original solver modes with -c or -f")
    legacy.add_argument("--update_truths", action="store_true",
                        help="Stage candidate truth files under a fresh output directory with -c or -f")
    legacy.add_argument("--ignore", nargs="*", default=[])
    legacy.add_argument("--default_tolerance", type=float, default=1e-10)
    legacy.add_argument("--emtg_solver", choices=["SNOPT", "IPOPT"])
    legacy.add_argument("--emtg_feasibility_tolerance", type=float)
    legacy.add_argument("--emtg_optimality_tolerance", type=float)
    legacy.add_argument("--emtg_major_iterations", type=int)
    legacy.add_argument("--emtg_max_run_time", type=int)
    legacy.add_argument("--emtg_quiet_nlp", type=int, choices=[0, 1])
    args = parser.parse_args()
    if min(args.timeout, args.repeat) < 1:
        parser.error("timeout and repeat must be positive")
    if args.update_truths:
        if not (args.cases or args.folders):
            parser.error("Select explicit -c or -f inputs to stage candidate truths")
        args.legacy = True
    if args.legacy and not (args.cases or args.folders or args.failure):
        parser.error("--legacy requires -c, -f or --failure")
    if args.strict_nasa and args.legacy:
        parser.error("--strict-nasa applies only to scientific replays")
    if not args.legacy and (args.ignore or args.default_tolerance != 1e-10 or args.emtg_solver == "SNOPT"
                            or any(v is not None for k, v in vars(args).items()
                                   if k.startswith("emtg_") and k not in ("emtg_solver", "emtg_quiet_nlp"))):
        parser.error("Solver and Comparatron overrides require --legacy -c or -f")
    args.emtg = args.emtg.resolve()
    return args


def select(args, refs, missions):
    if args.failure:
        selected = make_tests_list([args.failure.as_posix() + "/"], "failed", TESTS.as_posix())
    elif args.cases or args.folders or args.smoke:
        names = args.cases or args.folders or SMOKE_TEST_CASES
        selected = make_tests_list([s.removesuffix(".emtgopt") for s in names], "cases",
                                   TESTS.as_posix(), HERE.as_posix())
    else:
        selected = ([] if args.nasa else ["mission_tests/" + n for n in missions])
        if not args.mission:
            selected.extend(refs)
        return selected

    cases = []
    for item in selected:
        stem = Path(item)
        if not stem.is_absolute() and (TESTS / (item + ".emtgopt")).is_file():
            stem = TESTS / stem
        stem = stem.resolve()
        require(Path(str(stem) + ".emtgopt").is_file(), f"Missing case {item}")
        case = stem.as_posix() if args.legacy else stem.relative_to(TESTS).as_posix()
        if not args.legacy:
            require(case in refs or case in {"mission_tests/" + n for n in missions},
                    f"Unknown scientific case {case}. Use --legacy for custom truth comparisons.")
        if case not in cases:
            cases.append(case)
    return cases


def launch(args, folder, metrics):
    start = time.perf_counter()
    try:
        with (folder / "emtg.log").open("wb") as log:
            process = subprocess.run([args.emtg, "run.emtgopt"], cwd=folder, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT, timeout=args.timeout)
        metrics["returncode"] = process.returncode
        require(process.returncode == 0, f"EMTG exited with code {process.returncode}")
    finally:
        metrics["wall_seconds"] = time.perf_counter() - start


def legacy_case(args, case, folder, metrics, universe):
    import Mission
    import MissionOptions

    require(args.update_truths or Path(case + ".emtg").is_file(), f"Missing truth {case}")
    options = MissionOptions.MissionOptions(case + ".emtgopt")
    overrides = {k: v for k, v in vars(args).items() if k.startswith("emtg_")}
    apply_test_options_overrides(options, TESTS.as_posix()+"/", ".", case, **overrides)
    options.universe_folder = universe.as_posix() + "/"
    for journey in options.Journeys:
        journey.universe_folder = options.universe_folder
        journey.central_body_gravity_file = (universe / "gravity_files" /
                                             Path(journey.central_body_gravity_file).name).as_posix()
    options.mission_name = Path(case).name
    options.write_options_file(str(folder / "run.emtgopt"), not options.print_only_non_default_options)
    launch(args, folder, metrics)
    report = folder / (options.mission_name + ".emtg")
    require(report.is_file(), "Missing nominal report")
    candidate = Mission.Mission(str(report))
    require(candidate.Journeys and all(j.missionevents for j in candidate.Journeys), "Empty mission")
    if args.update_truths:
        metrics["staged_truth"] = report.name
        return
    ok, _ = candidate.Comparatron(
        baseline_path=case + ".emtg", csv_file_name=str(folder / "comparison.csv"),
        default_tolerance=args.default_tolerance, attributes_to_ignore=args.ignore)
    require(ok, "Comparatron differences")


def run_case(args, case, folder, metrics, refs, universe):
    if args.legacy:
        return legacy_case(args, case, folder, metrics, universe)
    from regression import accept, configure, read_report

    truth = read_report(TESTS / (case + ".emtg")) if case in refs else None
    (folder / "run.emtgopt").write_text(configure(case, universe, truth, args.emtg_quiet_nlp), encoding="utf-8")
    launch(args, folder, metrics)
    accept(case, folder, refs.get(case), truth, universe, metrics, args.strict_nasa)


def summarize(output, records, metadata, baseline=None):
    failed = list(dict.fromkeys(r["case"] for r in records if r["status"] == "failed"))
    (output / "failed_tests.csv").write_text("List of failed runs:\n" + "".join(s+"\n" for s in failed),
                                              encoding="utf-8")
    with (output / "test_results.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(dict.fromkeys(k for r in records for k in r)))
        writer.writeheader()
        writer.writerows(records)
    benchmarks = {}
    for case in dict.fromkeys(r["case"] for r in records):
        runs = [r for r in records if r["case"] == case]
        stats = {"runs": len(runs), "failures": sum(r["status"] == "failed" for r in runs)}
        for key in ("wall_seconds", "iteration_count", "objective", "runtime_seconds"):
            values = [r[key] for r in runs if isinstance(r.get(key), (int, float))]
            if values:
                stats[key] = dict(median=statistics.median(values), maximum=max(values), minimum=min(values))
        if any(r.get("solver_mode") for r in runs):
            stats["accepted_solves"] = sum(r["status"] == "passed" for r in runs)
        if baseline and case in baseline["benchmarks"]:
            previous = baseline["benchmarks"][case]
            stats["relative_to_baseline"] = {
                key: stats[key]["median"] / previous[key]["median"]
                for key in ("wall_seconds", "runtime_seconds", "iteration_count")
                if key in stats and key in previous and previous[key]["median"] > 0
            }
        benchmarks[case] = stats
    counts = {status: sum(r["status"] == status for r in records)
              for status in ("passed", "known_difference", "failed")}
    nasa = [r for r in records if "nasa_differences" in r]
    if nasa:
        metadata["nasa_replays"] = dict(
            compared=len(nasa), feasible=sum(r["feasible"] for r in nasa),
            matching_except_x_bounds=sum(r["nasa_nonbound_differences"] == 0 for r in nasa),
            matching_all_fields=sum(r["nasa_differences"] == 0 for r in nasa))
        print("NASA replays:", metadata["nasa_replays"])
    summary = dict(metadata, counts=counts, benchmarks=benchmarks, results=records)
    (output / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    print(f"{len(records)} runs: {counts}")
    return int(bool(failed))


def main():
    args = arguments()
    require(args.emtg.is_file(), f"Missing executable {args.emtg}")
    refs, missions = {}, {}
    if not args.legacy:
        from regression import MISSIONS, inventory
        refs, missions = inventory(), MISSIONS
    cases = select(args, refs, missions)
    require(cases, "Empty Testatron selection")
    baseline = None
    if args.baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        require(baseline.get("schema_version") == 1 and set(cases) <= baseline["benchmarks"].keys(),
                "Benchmark does not cover this selection")
    output = (args.output or HERE / "output" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
    output.mkdir(parents=True, exist_ok=False)
    print(f"OUTPUT_DIRECTORY: {output}", flush=True)
    metadata = {"schema_version": 1, "platform": platform.platform(), "executable": str(args.emtg),
                "repeat": args.repeat, "timeout": args.timeout, "legacy": args.legacy,
                "strict_nasa": args.strict_nasa}
    if baseline:
        metadata["baseline"] = str(args.baseline)
    from regression import sha256, stage
    universe = HERE / "universe"
    if args.legacy:
        sys.path.insert(0, str(args.pyemtg.resolve()))
        universe = Path(os.environ.get("EMTG_TEST_UNIVERSE", universe)).resolve()
    if not args.legacy or ("EMTG_TEST_UNIVERSE" not in os.environ and
                           not any((universe / "ephemeris_files").glob("*.bsp"))):
        universe = stage(output)
    metadata["executable_sha256"] = sha256(args.emtg)
    metadata["kernels"] = {p.name: sha256(p) for p in sorted((universe / "ephemeris_files").iterdir())
                           if p.suffix in (".bsp", ".tls", ".tpc")}
    records = []
    for index in range(args.repeat):
        for case in cases:
            folder = output / f"{len(records)+1:04d}"
            folder.mkdir()
            metrics = dict(case=case, repeat=index+1, folder=folder.name, status="passed")
            try:
                run_case(args, case, folder, metrics, refs, universe)
            except Exception as error:
                metrics.update(status="failed", error=f"{type(error).__name__}: {error}")
            records.append(metrics)
            print(folder.name, metrics["status"], case, metrics.get("error", ""), flush=True)
    return summarize(output, records, metadata, baseline)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f"Testatron: {error}")
