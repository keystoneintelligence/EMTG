"""Deterministic rounds, process isolation and case-granular restart."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
from threading import Event
from uuid import uuid4

from PyEMTG.OuterLoop.canonical import content_hash, file_sha256
from PyEMTG.OuterLoop.seeds import SeedArtifact, SeedInventory, direct_compatibility

from .model import Campaign, descriptions, seeded
from .engine import Engine, parse_report


def atomic(path, text):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def save(path, data):
    atomic(path, json.dumps(data, indent=2, allow_nan=False, sort_keys=True) + "\n")


@contextmanager
def exclusive(root):
    """Advisory writer lock released by the OS even after an unclean exit."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another process is running this study") from exc
        yield


def validate_outcome(row):
    """Fail closed on inconsistent rows supplied through the public API."""
    flag = row.get("converged")
    status = row.get("optimality")
    if flag is not None and type(flag) is not bool:
        raise ValueError("Expected a boolean or unknown convergence flag")
    if flag is True:
        code = {"converged": 0, "acceptable": 1}.get(status)
        if (row.get("feasible") is not True or "error" in row or row.get("source") != "solver"
                or row.get("reason") != status or type(row.get("code")) is not int or row["code"] != code):
            raise ValueError("Inconsistent IPOPT convergence evidence")
    elif status not in (None, "unverified", "not_applicable"):
        raise ValueError("Optimality requires a verified solver endpoint")


def frontier(rows, maximize=False, *, require_converged=False):
    best = {}
    for row in sorted(rows, key=lambda r: (r["round"], r["case"])):
        validate_outcome(row)
        if not row.get("feasible") or (require_converged and row.get("converged") is not True):
            continue
        index = row["case"]
        if index not in best or (row["score"] - best[index]["score"]) * (-1 if maximize else 1) < 0:
            best[index] = row
    return best


def export_seeds(rows, phenotypes, path, *, maximize=False, require_converged=False):
    """Use caller-supplied OuterLoop phenotypes to retain exact structural metadata."""
    inventory = SeedInventory()
    for index, row in frontier(rows, maximize, require_converged=require_converged).items():
        inventory.add(SeedArtifact.create(
            row["folder"], phenotypes[index], row["labels"], row["vector"], True,
            objective=row["score"], family=str(index),
            metadata={k: row.get(k) for k in ("round", "converged", "optimality", "reason", "source", "code")}))
    inventory.to_file(path)
    return inventory


def import_seeds(plan, phenotypes, seeds):
    """Apply explicit case-index to OuterLoop SeedArtifact assignments."""
    cases = list(plan.cases)
    for i, seed in seeds.items():
        if not 0 <= i < len(cases) or not seed.feasible:
            raise ValueError(f"Invalid or infeasible OuterLoop seed for case {i}")
        case = cases[i]
        match = direct_compatibility(seed, phenotypes[i], descriptions(case.options))
        if not match.compatible:
            raise ValueError(match.reason)
        cases[i] = replace(case, options=seeded(case.options, seed.xdescriptions, seed.decision_vector),
                           initial_source="OuterLoop " + seed.seed_id)
    return replace(plan, cases=tuple(cases))


def attempt_key(plan_hash, iteration, index, parent, seed):
    return content_hash([plan_hash, iteration, index, parent, seed and seed["vector"]])


def checkpoint(path, root, key, metric):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        row = data["row"]
        if data["hash"] != content_hash([key, row]) or "error" in row:
            return None
        for name, digest in row["artifacts"].items():
            if file_sha256(root / row["folder"] / name) != digest:
                return None
        # Also upgrade pre-validation checkpoints from the original evidence.
        if "filename" in row:
            folder = root / row["folder"]
            sidecar, = [name for name in row["artifacts"] if name.endswith(".result.json")]
            row.update(parse_report(folder / row["filename"], metric, folder / sidecar))
        validate_outcome(row)
        return row
    except (OSError, ValueError, KeyError, TypeError):
        return None


def saved_rows(plan, root):
    """Recover verified attempts even if the summary was edited or publication was interrupted."""
    rows, best = [], {}
    plan_hash = content_hash(plan)
    for iteration in range(plan.rounds):
        directory = root / "results" / f"Iteration{iteration}"
        if not directory.is_dir():
            break
        complete = True
        for index in range(len(plan.cases)):
            parent = plan.neighbor(index, best) if best else None
            key = attempt_key(plan_hash, iteration, index, parent, best.get(parent))
            row = checkpoint(directory / f"Case{index}.json", root, key, plan.metric)
            if row is None:
                complete = False
            else:
                rows.append(row)
        if not complete:
            break  # Later rounds depend on this round's seed selection.
        best = frontier(rows, plan.maximize)
    return rows


def run(plan: Campaign, engine: Engine, output, *, workers=1, resume=False, cancel=None, progress=None,
        grid=None):
    """Run fixed-budget solves. Only complete rounds supply seeds for the next round."""
    from .report import publish

    root = Path(output).resolve()
    cancel = cancel or Event()
    if type(workers) is not int or workers < 1:
        raise ValueError("Expected a positive worker count")
    with exclusive(root):
        manifest = root / "campaign.json"
        identity = dict(schema=1, plan=content_hash(plan), inputs=engine.identity(),
                        rounds=plan.rounds, policy=plan.policy)
        if grid is not None:
            identity["grid"] = grid
        if manifest.exists():
            if not resume:
                raise FileExistsError("Existing campaign. Use resume or a new directory.")
            if json.loads(manifest.read_text(encoding="utf-8")) != identity:
                raise ValueError("Campaign, solver or inputs changed. Choose a new output directory.")
        else:
            if resume or any(p.name != ".lock" for p in root.iterdir()):
                raise ValueError("Expected a fresh empty directory or an existing checkpoint")
            save(manifest, identity)

        rows = []
        best = {}
        for iteration in range(plan.rounds):
            if cancel.is_set():
                break
            directory = root / "results" / f"Iteration{iteration}"
            directory.mkdir(parents=True, exist_ok=True)

            def execute(index):
                if cancel.is_set():
                    return None
                parent = plan.neighbor(index, best) if best else None
                seed = best.get(parent)
                key = attempt_key(identity["plan"], iteration, index, parent, seed)
                path = directory / f"Case{index}.json"
                saved = checkpoint(path, root, key, plan.metric)
                if saved:
                    return saved
                work = directory / f"Case{index}-{uuid4().hex[:8]}"
                work.mkdir()
                case = plan.cases[index]
                row = dict(case=index, round=iteration, coordinates=dict(case.coordinates),
                           folder=work.relative_to(root).as_posix(), seed=parent,
                           seed_round=seed["round"] if seed else None,
                           initial_source=case.initial_source if seed is None else "neighbor")
                try:
                    row.update(engine.solve(plan, index, iteration, seed, work, cancel))
                except InterruptedError:
                    cancel.set()
                    return None
                except (ValueError, OSError, RuntimeError, KeyError) as exc:
                    row.update(error=f"{type(exc).__name__}: {exc}", feasible=False)
                save(path, dict(row=row, hash=content_hash([key, row])))
                return row

            with ThreadPoolExecutor(max_workers=workers) as pool:
                pending = [pool.submit(execute, i) for i in range(len(plan.cases))]
                try:
                    for future in as_completed(pending):
                        row = future.result()
                        if row is not None:
                            rows.append(row)
                            if progress:
                                progress(row)
                except BaseException:
                    cancel.set()
                    raise
            rows.sort(key=lambda r: (r["round"], r["case"]))
            best = frontier(rows, plan.maximize)
            publish(root, plan, rows, "IPOPT")
            if any("error" in row for row in rows):
                raise RuntimeError("Incomplete campaign. Inspect summary.json and resume to retry failures.")
        return rows
