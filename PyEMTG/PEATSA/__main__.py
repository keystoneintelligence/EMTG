"""Command line and local desktop entry point."""
import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from . import Campaign, Engine, from_legacy, load_study, run
from .evm import prepare_engine, reconstruct, warm_start
from .report import publish, snapshot
from .workspace import Workspace, serve


def main():
    parser = argparse.ArgumentParser(prog="python -m PyEMTG.PEATSA")
    parser.add_argument("action", choices=["archive", "run", "gui"])
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--study", type=Path, help="JSON plan. Defaults to the Earth–Venus–Mars study")
    source.add_argument("--menu", type=Path, help="Historical literal Python menu")
    parser.add_argument("--template", type=Path)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--output", "-o", type=Path, default=Path("_local/peatsa"))
    parser.add_argument("--executable", "-e", type=Path)
    parser.add_argument("--propulator", type=Path, help="Override PropulatorDriver for recovery studies")
    parser.add_argument("--hardware", type=Path)
    parser.add_argument("--universe", type=Path)
    parser.add_argument("--workers", "-j", type=int, default=2)
    parser.add_argument("--iterations", type=int, default=300)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--template-start", action="store_true",
                        help="Start EVM from the common tutorial guess instead of round-zero solutions")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        with TemporaryDirectory(prefix="peatsa-") as temp:
            budgets = dict(iterations=args.iterations, timeout=args.timeout)
            engine = reference = template = None
            if args.study or args.menu or args.template:
                if args.action == "archive":
                    parser.error("archive uses the NASA tutorial only")
                if args.menu and not args.template:
                    parser.error("Use --template to locate the legacy base mission")
                if not (args.universe and args.hardware and args.executable):
                    parser.error("Custom studies require --universe, --hardware and -e")
                engine = Engine(args.executable, args.universe, args.hardware, **budgets)
                if args.study:
                    plan = load_study(args.study, engine=engine, driver=args.propulator)
                elif args.menu:
                    plan = from_legacy(args.menu, args.template, args.csv)
                else:
                    plan = Campaign.batch(args.template)
                    template = plan.cases[0].options
            else:
                plan, records = reconstruct()
                if args.action == "archive":
                    args.output.mkdir(parents=True, exist_ok=False)
                    publish(args.output, plan, records, "NASA archive")
                    print("Verified 72 cases, 72 seed choices, 143 reports and both incumbent tables.")
                    print(args.output.resolve() / "index.html")
                    return 0
                reference = snapshot(plan, records, "NASA archive")
                if not args.template_start:
                    plan = warm_start(plan, records)
                if args.executable:
                    engine = prepare_engine(args.executable, Path(temp) / "assets", **budgets)
            if args.action == "gui":
                serve(Workspace(plan, reference, engine, args.output, args.workers, template), not args.no_browser)
                return 0
            if engine is None:
                parser.error("run requires -e PATH_TO_EMTG")
            rows = run(plan, engine, args.output, workers=args.workers, resume=args.resume)
            print(f"{len(rows)} attempts, {sum(r['feasible'] for r in rows)} feasible, "
                  f"{sum(r['converged'] for r in rows)} solver-converged")
            print(args.output.resolve() / "index.html")
            return 0 if any(r["feasible"] for r in rows) else 2
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
