"""Safe file-based studies and explicit mission-specific generator interfaces."""
from __future__ import annotations

import ast
from dataclasses import replace
from itertools import product
import json
import math
from pathlib import Path
from typing import Callable

from PyEMTG.OuterLoop.randomness import random_stream

from .engine import overlay
from .recovery import maneuvers, outages
from .model import Campaign, Case, Mode, OPTION, numeric, trades, update_option

OBJECTIVES = {
    "M.total_deterministic_deltav": "deterministic_delta_v",
    "M.final_mass_including_propellant_margin": "delivered_mass",
    "M.total_flight_time_years": "flight_time",
}


def editable_axes(template):
    """Expose only present, continuous mission inputs, with their original units."""
    axes = ["MO." + key for key in (
        "launch_window_open_date", "maximum_mass", "power_at_1_AU", "IspLT", "IspChem", "Thrust",
        "engine_duty_cycle", "thrust_scale_factor", "LV_margin", "LV_adapter_mass",
        "maximum_electric_propellant", "electric_propellant_margin", "total_flight_time_bounds[1]")]
    for j in range(template.count("BEGIN_JOURNEY")):
        axes.extend(f"MO.Journeys[{j}].{key}" for key in (
            "initial_impulse_bounds[1]", "flight_time_bounds[1]", "wait_time_bounds[1]",
            "forced_initial_coast", "forced_terminal_coast"))
    for path in axes:
        try:
            update_option(template, path, 1)
        except ValueError:
            continue
        yield path


def design(template, grid):
    """A bounded interactive grid. Use a study file for larger campaigns."""
    allowed = set(editable_axes(template))
    axes, windows = {}, {}
    if len(grid) > 2:
        raise ValueError("Use up to two axes")
    for axis in grid:
        key = axis["name"]
        if key not in allowed or key in axes:
            raise ValueError("Select distinct template options")
        values = [numeric(v.strip()) for v in axis["values"].split(",")]
        distance = numeric(axis["distance"])
        if len(set(values)) != len(values) or distance < 0:
            raise ValueError("Use distinct values and a nonnegative seed distance")
        axes[key] = values
        windows[key] = (-distance, distance)
    if math.prod(map(len, axes.values())) > 1000:
        raise ValueError("The interactive grid supports up to 1000 cases")
    if not axes:
        return Campaign((Case(template),), Mode.BATCH)
    return Campaign.trade(template, (dict(zip(axes, row)) for row in product(*axes.values())),
                          windows=windows)


def literal_menu(path):
    result = {}
    for node in ast.parse(Path(path).read_text(encoding="utf-8-sig")).body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            raise ValueError(f"Only literal assignments are supported at line {node.lineno}")
        result[node.targets[0].id] = ast.literal_eval(node.value)
    return result


def from_legacy(menu_path, template, csv_path=None):
    """Import data from a menu. The historical executable remains available for trusted hooks."""
    menu = literal_menu(menu_path)
    mode = Mode(menu["PEATSA_type"])
    if mode not in (Mode.TRADE, Mode.BATCH):
        raise ValueError(f"{mode.name} requires a case provider or prepared options")
    if (menu.get("start_type", "Fresh") != "Fresh" or menu.get("only_rerun_if")
            or menu.get("constraint_walking") or menu.get("seed_folders")
            or menu.get("initial_guess_type", "copy") != "copy" or menu.get("objective_type", 0)):
        raise ValueError("Use the historical runner for custom restart, constraints or seed strategies")
    criteria = menu.get("seed_criteria", [])
    if any(strategy != 2 for _, _, _, strategy in criteria):
        raise ValueError("Only best-objective legacy seeds (2) can be imported")
    metric = menu.get("objective_formula", "M.total_deterministic_deltav")
    if metric not in OBJECTIVES or menu.get("max_or_min", "min") not in ("min", "max"):
        raise ValueError(f"Unsupported objective {metric}")
    settings = dict(rounds=menu.get("max_iterations", 1), metric=OBJECTIVES[metric],
                    maximize=menu.get("max_or_min") == "max",
                    allow_self=bool(menu.get("allow_cases_to_seed_themselves", 1)),
                    windows={key: (lo, hi) for key, lo, hi, _ in criteria})
    source = Path(template).read_text(encoding="utf-8-sig")
    overrides = {}
    for test, statement in menu.get("override_options", []):
        key, sep, value = statement.partition("=")
        if test != "1" or not sep or not OPTION.fullmatch(key.strip()) or "[" in key:
            raise ValueError(f"Unsupported conditional or indexed override {statement}")
        key = key.strip()[3:]
        if key in ("HardwarePath", "universe_folder"):
            continue  # explicit engine paths
        value = ast.literal_eval(value.strip())
        numeric(value)
        overrides[key] = value
    source = overlay(source, overrides)
    if mode == Mode.BATCH:
        return Campaign((Case(source),), mode, **settings)
    (old_path, kind), = menu["trade_study_options_files"]
    path = Path(csv_path) if csv_path else Path(menu_path).parent / Path(old_path).name
    return Campaign.trade(source, trades(path.read_text(encoding="utf-8-sig"), kind), **settings)


def load_study(path, *, engine=None, driver=None):
    """JSON paths are relative to the study file. Inputs are trusted local EMTG options."""
    path = Path(path).resolve()
    config = json.loads(path.read_text(encoding="utf-8"))
    mode = Mode(config.pop("mode"))
    root = path.parent
    if "prepared" in config:
        items = config.pop("prepared")
        cases = tuple(Case((root / item["file"]).read_text(encoding="utf-8-sig"),
                           item.get("coordinates", {}), item.get("family", str(i)))
                      for i, item in enumerate(items))
        return Campaign(cases, mode, **config)
    template = root / config.pop("template")
    if mode == Mode.BATCH:
        return Campaign.batch(template, **config)
    if mode in (Mode.MISSED_THRUST, Mode.MISSED_THRUST_TRADE, Mode.MANEUVER_MONTE_CARLO):
        source = template.read_text(encoding="utf-8-sig")
        if mode == Mode.MANEUVER_MONTE_CARLO:
            return monte_carlo(Case(source), engine=engine, driver=driver, **config)
        base = Case(source)
        if mode == Mode.MISSED_THRUST_TRADE:
            table = (root / config.pop("csv")).read_text(encoding="utf-8-sig")
            base = Campaign.trade(source, trades(table, config.pop("format", 1)))
        return missed_thrust(base, engine=engine, driver=driver, **config)
    if mode != Mode.TRADE:
        raise ValueError(f"{mode.name} needs prepared cases or a Python generator")
    table = (root / config.pop("csv")).read_text(encoding="utf-8-sig")
    return Campaign.trade(template.read_text(encoding="utf-8-sig"),
                          trades(table, config.pop("format", 1)), **config)


def missed_thrust(reference: Case | Campaign, epochs, recover: Callable | None = None, *,
                  outage_s=None, engine=None, driver=None, **settings):
    """Modes 1 and 3. Supply an outage duration in seconds or a custom recovery function."""
    trade = isinstance(reference, Campaign)
    bases = reference.cases if trade else (reference,)
    dates = tuple(map(numeric, epochs))
    if not dates or len(set(dates)) != len(dates):
        raise ValueError("Provide unique outage epochs")
    if (recover is None) == (outage_s is None) or (recover is not None and not callable(recover)):
        raise ValueError("Provide either outage_s or a recovery function")
    cases = []
    for base in bases:
        if recover is None:
            cases.extend(outages(base, dates, outage_s, engine, driver))
            continue
        for mjd in dates:
            source = recover(base, mjd)
            cases.append(replace(base, options=source, coordinates={**base.coordinates, "Outage MJD": mjd}))
    return Campaign(tuple(cases), Mode.MISSED_THRUST_TRADE if trade else Mode.MISSED_THRUST, **settings)


def monte_carlo(reference: Case, samples, sigmas, propagate: Callable | None = None, *,
                step=None, engine=None, driver=None, seed=0, **settings):
    """Mode 5. Draw independent magnitude and two pointing errors per sample."""
    if type(samples) is not int or samples < 1:
        raise ValueError("Provide a positive sample count")
    sigmas = tuple(map(numeric, sigmas))
    if len(sigmas) != 3 or min(sigmas) < 0:
        raise ValueError("Provide three nonnegative deviations")
    if (propagate is None) == (step is None) or (propagate is not None and not callable(propagate)):
        raise ValueError("Provide either a step or a maneuver propagator")
    draws = []
    for i in range(samples):
        rng = random_stream(seed, "maneuver", i)
        draws.append(tuple(rng.gauss(0, s) for s in sigmas))
    options = (maneuvers(reference, step, draws, engine, driver) if propagate is None
               else [propagate(reference, errors) for errors in draws])
    cases = []
    for i, errors in enumerate(draws):
        coordinates = dict(zip(("Magnitude error", "Pointing 1 (rad)", "Pointing 2 (rad)"), errors))
        cases.append(Case(options[i], {"Sample": i, **coordinates}, f"sample-{i}",
                          "Propulator maneuver" if propagate is None else "template"))
    return Campaign(tuple(cases), Mode.MANEUVER_MONTE_CARLO, seed=seed, **settings)
