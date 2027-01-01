"""Reconstruct the tutorial's two historical rounds and prepare live IPOPT solves."""
from __future__ import annotations

import csv
import gzip
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PyEMTG.OuterLoop.canonical import file_sha256
from scripts.prepare_test_ephemeris import prepare

from .campaign import frontier
from .engine import Engine, parse_report
from .model import Campaign, Case, DATE, IMPULSE, seeded, trades

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "docs/0_Users/tutorial/Tutorial_EMTG_Files/EVM_PEATSA.zip"
BASE = "EVM_PEATSA/EVM/"
RUN = BASE + "PEATSA_run/"
WINDOWS = {DATE: (-30.1, 30.1), IMPULSE: (-1.1, 1.1)}


def archive():
    if file_sha256(ARCHIVE) != "3b254a4c35526b416cd4ee4a3ac9f9c3dc9660789e1cbc4dd54a56d0dece14cb":
        raise ValueError("Unexpected EVM archive checksum")
    return ZipFile(ARCHIVE)


def reconstruct():
    """Read only the pinned data members. Never run an archived script."""
    def fixed_lines(text):
        return [s for s in text.splitlines() if not s.startswith(
            ("mission_name ", "launch_window_open_date ", "initial_impulse_bounds "))]

    with archive() as z, TemporaryDirectory() as tmp:
        grid = trades(z.read(BASE + "peatsa_options.csv").decode(), 1)
        template = z.read(RUN + "cases/Iteration0/TradeStudy_Case0.emtgopt").decode()
        plan = Campaign.trade(template, grid, rounds=2, windows=WINDOWS)
        if len(grid) != 72:
            raise ValueError("Expected 12 launch windows and six impulse limits")
        rows = []
        previous = {}
        for iteration in range(2):
            for index, values in enumerate(grid):
                parent = plan.neighbor(index, previous)
                stem = f"TradeStudy_Case{index}"
                if iteration:
                    stem += f"_seeded_by_TradeStudy_Case{parent}"
                # Validate every independently selected neighbor against the archived input.
                source = z.read(RUN + f"cases/Iteration{iteration}/{stem}.emtgopt").decode()
                for key, value in values.items():
                    name = "launch_window_open_date" if key == DATE else "initial_impulse_bounds"
                    line, = [s for s in source.splitlines() if s.startswith(name + " ")]
                    if float(line.split()[-1]) != value:
                        raise ValueError(f"Incorrect grid value for {stem}")
                if not iteration and fixed_lines(source) != fixed_lines(template):
                    raise ValueError(f"Unexpected template difference for {stem}")
                folder = RUN + f"results/Iteration{iteration}"
                filename = stem + ".emtg"
                row = dict(case=index, round=iteration, seed=parent, seed_round=0 if iteration else None,
                           coordinates=values, folder=folder, filename=filename, initial_source="NASA")
                if iteration == 1 and index == 36:
                    if folder + "/" + filename in z.namelist():
                        raise ValueError("Unexpected Case36 report")
                    row.update(error="No second-round report in NASA archive", feasible=False)
                else:
                    report = Path(tmp) / filename
                    report.write_bytes(z.read(folder + "/" + filename))
                    row.update(parse_report(report, plan.metric))
                rows.append(row)
            previous = frontier(rows)
            reference = z.read(RUN + f"docs/Iteration{iteration}.csv").decode()
            names = set()
            for ref in csv.DictReader(reference.splitlines()):
                i = int(ref["Mission Name"].split("Case")[1].split("_")[0])
                names.add(i)
                best = previous[i]
                # NASA retained the later file for an exact Case69 tie.
                chosen, = [r for r in rows if r["case"] == i and r["filename"] == ref["Filename"]]
                if (chosen["score"] != best["score"]
                        or not math.isclose(best["score"], float(ref["PEATSA objective"]), rel_tol=1e-12)
                        or not math.isclose(best["mass"], float(ref["Final Mass [kg]"]), rel_tol=1e-12)):
                    raise ValueError(f"Archived result mismatch at round {iteration}, case {i}")
            if names != set(range(72)):
                raise ValueError("Incomplete archived frontier")
        return plan, rows


def warm_start(plan, rows):
    """Give each grid point only its own round-zero vector, never the final frontier."""
    first = frontier(r for r in rows if r["round"] == 0)
    return Campaign(tuple(Case(seeded(case.options, first[i]["labels"], first[i]["vector"]),
                               case.coordinates, initial_source="NASA round 0")
                          for i, case in enumerate(plan.cases)), rounds=plan.rounds, windows=plan.windows)


def prepare_engine(executable, assets, **budgets):
    """Build the bounded EVM fixture in a new directory outside campaign outputs."""
    assets = Path(assets).resolve()
    assets.mkdir(parents=True, exist_ok=False)
    universe = assets / "universe"
    prepare(universe)
    supplemental = universe / "ephemeris_files/ref.bsp"
    supplemental.write_bytes(gzip.decompress((ROOT / "tests/fixtures/testatron/ref.bsp.gz").read_bytes()))
    if file_sha256(supplemental) != "057f42123769b15d94ca8ebe3cbd8aee0d3112ed8b106846dc6fb6b40656b11e":
        raise ValueError("Unexpected supplemental kernel checksum")
    hardware = assets / "hardware"
    hardware.mkdir()
    with archive() as z:
        for name in z.namelist():
            if name.startswith(BASE + "hardware_models/") and not name.endswith(("/", "OUTPUT")):
                (hardware / Path(name).name).write_bytes(z.read(name))
    return Engine(Path(executable), universe, hardware, **budgets)
