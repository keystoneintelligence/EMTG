"""Native IPOPT adapter shared by parallel and serial PEATSA runs."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import shutil

from PyEMTG.OuterLoop.canonical import file_sha256
from PyEMTG.OuterLoop.process import run_process
from PyEMTG.OuterLoop.randomness import derive_seed
from PyEMTG.Results import EMTGResultParser

from .model import numeric, seeded


def parse_report(report, metric, sidecar=None):
    result = EMTGResultParser().parse(report, solver_result_path=sidecar)
    if not result.complete or not result.xdescriptions or not result.decision_vector:
        raise ValueError(result.failure_reason or "Missing trajectory decision vector")
    m = result.metrics
    if metric not in m:
        raise ValueError(f"Missing metric {metric}")
    if any(not math.isfinite(v) for v in (*result.decision_vector, *result.constraint_vector)):
        raise ValueError("Non-finite trajectory vector")
    row = dict(feasible=result.feasible, score=numeric(m[metric]), violation=result.violation,
               labels=list(result.xdescriptions), vector=list(result.decision_vector),
               mass=m.get("delivered_mass"), flight_days=m.get("flight_time"),
               c3=m.get("departure_c3"), launch_mjd=m.get("launch_epoch"),
               delta_v=m.get("deterministic_delta_v"), attempts=m.get("optimizer_solution_attempts"),
               converged=m.get("optimizer_converged"), reason=m.get("optimizer_termination_reason"),
               optimality=m.get("optimizer_optimality", "unverified"), code=m.get("optimizer_raw_solver_code"),
               source=m.get("optimizer_solution_source"), iterations=m.get("optimizer_iteration_count"))
    if sidecar:
        record = json.loads(sidecar.read_text(encoding="utf-8"))
        if (record["solver"] != "IPOPT" or record["inner_loop"] != "NLP"
                or record["solver_mode"] != "Optimize"):
            raise ValueError("Expected an IPOPT solve")
        residuals = [numeric(record[key]) for key in ("constraint_violation", "bound_violation")]
        if min(residuals) < 0:
            raise ValueError("Negative residual in solver report")
        residual = max(residuals)
        if result.feasible and residual > numeric(record["requested"]["feasibility_tolerance"]):
            raise ValueError("Feasible flag conflicts with reported residual")
        row["violation"] = residual
    json.dumps(row, allow_nan=False)
    return row


def overlay(source, settings):
    aliases = {"snopt_feasibility_tolerance": "NLP_feasibility_tolerance",
               "snopt_optimality_tolerance": "NLP_optimality_tolerance",
               "snopt_major_iterations": "NLP_iteration_limit",
               "snopt_max_run_time": "NLP_max_run_time"}
    lines = [line for line in source.splitlines()
             if not line.split() or aliases.get(line.split()[0], line.split()[0]) not in settings]
    return "\n".join([f"{k} {v}" for k, v in settings.items()] + lines) + "\n"


def isolate_table(source, hardware, folder):
    """Table modes write diagnostics beside their input, including during propagation."""
    if re.search(r"(?m)^engine_type\s+(14|15|16)\s*$", source):
        table = re.search(r"(?m)^ThrottleTableFile[ \t]+(.+)$", source)
        if table:
            original = hardware / table[1].strip()
            local = folder / "tables" / original.name
            local.parent.mkdir()
            shutil.copyfile(original, local)
            source = overlay(source, {"ThrottleTableFile": local.resolve().as_posix()})
    return source


@dataclass(frozen=True)
class Engine:
    executable: Path
    universe: Path
    hardware: Path
    iterations: int = 300
    timeout: int = 90

    def identity(self):
        def manifest(root):
            if not root.is_dir():
                raise ValueError(f"Missing input directory {root}")
            return {p.relative_to(root).as_posix(): file_sha256(p) for p in sorted(root.rglob("*"))
                    if p.is_file() and not p.name.endswith("ThrottleTableOUTPUT")}
        if self.iterations <= 0 or self.timeout <= 0:
            raise ValueError("Expected positive solver and timeout budgets")
        return dict(engine=file_sha256(self.executable), iterations=self.iterations, timeout=self.timeout,
                    universe=manifest(self.universe), hardware=manifest(self.hardware))

    def solve(self, plan, index, iteration, seed, folder, cancel):
        case = plan.cases[index]
        source = case.options
        if seed:
            source = seeded(source, seed["labels"], seed["vector"])
        source = isolate_table(source, self.hardware, folder)
        settings = dict(mission_name=f"TradeStudy_Case{index}", background_mode=1,
                        short_output_file_names=1, override_working_directory=1,
                        forced_working_directory=".", override_mission_subfolder=1,
                        forced_mission_subfolder=".", override_default_output_file_name=0,
                        universe_folder=self.universe.resolve().as_posix(),
                        HardwarePath=self.hardware.resolve().as_posix(),
                        NLP_solver_type=2, run_inner_loop=3, NLP_solver_mode=1,
                        NLP_iteration_limit=self.iterations, NLP_max_run_time=self.timeout,
                        quiet_NLP=1, MBH_RNG_seed=derive_seed(plan.seed, iteration, index, bits=31))
        (folder / "run.emtgopt").write_text(overlay(source, settings), encoding="utf-8")
        outcome = run_process([self.executable.resolve(), "run.emtgopt"], cwd=folder,
                              timeout_seconds=self.timeout, stdout_path=folder / "stdout.log",
                              stderr_path=folder / "stderr.log", cancel_event=cancel)
        if outcome.cancelled:
            raise InterruptedError("Cancelled")
        if outcome.timed_out:
            raise TimeoutError(f"Exceeded {self.timeout} s")
        if outcome.returncode != 0:
            raise RuntimeError(f"EMTG exit {outcome.returncode}. See {folder}")
        reports = list(folder.glob("*.emtg"))
        if len(reports) != 1:
            raise ValueError(f"Expected one trajectory in {folder}")
        sidecar = folder / (settings["mission_name"] + ".result.json")
        row = parse_report(reports[0], plan.metric, sidecar)
        return dict(row, seconds=outcome.runtime_seconds, filename=reports[0].name,
                    artifacts={p.name: file_sha256(p) for p in (reports[0], sidecar, folder / "run.emtgopt")})
