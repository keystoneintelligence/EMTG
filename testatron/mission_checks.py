"""Independent checks for the three public, heliocentric ICRF missions."""
import math

import numpy as np
from numpy.linalg import norm
from scipy.integrate import solve_ivp
import spiceypy as spice

from comparatron import number, require

MU = 132712440018.0  # Sun, km^3/s^2
AU = 149597870.691
DAY = 86400.0
G0 = 9.80665  # m/s^2
# mode, maximum feasibility residual, iteration ceiling, minimum final kg
MISSIONS = {
    "circular_coast": (None, 1e-9, 0, 500.0),
    "venus_flyby": ("FeasiblePoint", 1e-9, 80, 190.0),
    "mars_rendezvous": ("Optimize", 1e-8, 200, 2525.0),
}


def close(label, actual, expected, tolerance):
    require(abs(actual - expected) <= tolerance,
            f"{label}: {actual} vs {expected} (tolerance {tolerance})")


def validate_result(result, report, mode):
    """Validate the selected point, never infer convergence from a filename."""
    require(result["schema_version"] == 1 and result["run_completed"] is True, "Incomplete result")
    close("solver objective", number(result["objective"]), report["objective"], 1e-10)
    for key in ("bound_violation", "constraint_violation", "runtime_seconds"):
        require(number(result[key]) >= 0, f"Invalid {key}")
    require(type(result["feasible"]) is bool, "Missing feasibility")
    if mode is None:
        require(result["inner_loop"] == "RUN_TRIALX" and result["solver"] is None
                and result["termination_reason"] == "evaluation_only"
                and result["solution_source"] == "trialX" and result["converged"] is False
                and not result["attempts"], "Expected a trial-vector evaluation")
        return
    require(result["inner_loop"] == "NLP" and result["solver"] == "IPOPT"
            and result["solver_mode"] == mode and result["solution_source"] == "solver",
            "Expected an IPOPT solver point")
    require(result["solver_accepted"] is True and result["raw_solver_code"] == 0
            and result["termination_reason"] == "converged", "IPOPT did not converge")
    optimizing = mode == "Optimize"
    require(result["converged"] is optimizing and
            result["optimality"] == ("converged" if optimizing else "not_applicable"),
            "Incorrect optimality classification")
    selected = [a for a in result["attempts"] if a["attempt"] == result["selected_attempt"]]
    require(len(selected) == 1, "Missing or ambiguous selected attempt")
    for key in ("termination_reason", "raw_solver_code", "iteration_count", "solver_accepted",
                "feasible", "solution_source", "converged", "objective"):
        require(selected[0][key] == result[key], f"Selected attempt differs on {key}")


def check_solution(name, report, result):
    mode, tol, budget, mass_floor = MISSIONS[name]
    validate_result(result, report, mode)
    require(result["feasible"] is True and
            max(result["constraint_violation"], result["bound_violation"]) <= tol,
            "Infeasible mission")
    require(result["requested"]["feasibility_tolerance"] <= tol, "Relaxed feasibility tolerance")
    if mode:
        require(result["requested"]["optimality_tolerance"] <= .002, "Relaxed optimality tolerance")
        require(type(result["iteration_count"]) is int and 0 < result["iteration_count"] <= budget,
                "IPOPT iteration budget exceeded")
    for key in ("X", "F"):
        for i, (v, lo, hi) in enumerate(zip(report[key], report[key+"lo"], report[key+"hi"])):
            # X mixes days, km, kg and radians. F contains scaled constraints.
            window = tol if key == "F" else tol * max(1, hi - lo)
            require(lo - window <= v <= hi + window, f"{key}[{i}] out of bounds: {v}")
    events = report["events"]
    require(report["journeys"] == [[0, 0, "Sun", "132712440018", "ICRF"]], "Unexpected frame or body")
    structure = {
        "circular_coast": (17, 10, "departure", "coast", "LT_rndzvs"),
        "mars_rendezvous": (69, 31, "launch", "SFthrust", "LT_rndzvs"),
        "venus_flyby": (39, 26, "launch", "coast", "intercept"),
    }
    nx, nf, first, arc, last = structure[name]
    require(len(report["X"]) == nx and len(report["F"]) == nf, "Unexpected vector size")
    types = [first] + [arc]*10 + ["match_point"] + [arc]*10 + [last]
    if name == "venus_flyby":
        types = (["launch"] + ["coast"]*18 + ["chem_burn", "match_point", "coast",
                 "chem_burn", "coast", "upwr_flyby"] + ["coast"]*4 +
                 ["chem_burn", "match_point", "coast", "chem_burn"] + ["coast"]*15 + ["intercept"])
    require([e["type"] for e in events] == types, "Unexpected event sequence")
    require(all(e["number"] == i+1 and e["mass"] > 0 for i, e in enumerate(events)),
            "Invalid event number or mass")
    require(events[-1]["mass"] >= mass_floor, "Final mass below benchmark")
    close("dry mass", report["dry"], events[-1]["mass"], .0001)
    propellant = [report[k] for k in ("fuel", "oxidizer", "electric")]
    require(min(propellant) >= -1e-6, "Negative propellant")
    used = sum(propellant)
    burns = [delta(e) for e in events if e["type"] in ("chem_burn", "SFthrust")]
    close("deterministic delta-v", report["dv"], sum(map(norm, burns)), 1e-8)
    close("statistical delta-v", report["statistical_dv"], 0, 1e-8)
    if name == "venus_flyby":
        close("launch mass", events[0]["mass"], 525.2, .0001)
        close("chemical mixture ratio", report["oxidizer"], report["fuel"] * .925, .001)
        close("electric propellant", report["electric"], 0, .001)
        for burn, offset in zip(burns, (12, 17, 31, 36)):
            close("DSM vector", norm(burn - report["X"][offset:offset+3]), 0, 1e-9)
    elif name == "mars_rendezvous":
        close("electric propellant", report["electric"], used, .001)
        close("final mass decision", report["X"][6], report["dry"], 1e-7)
        require(990 <= report["X"][5] <= 1000, "Outside Mars transfer time window")
    close("mass balance", events[0]["mass"] - events[-1]["mass"], used, .001)
    days = events[-1]["jd"] - events[0]["jd"]
    close("duration", report["flight_years"] * 365.25, days, 2e-8)
    close("phase time", sum(x for x, label in zip(report["X"], report["Xnames"])
                            if label.endswith("phase flight time")), days, 2e-8)
    if mode:
        close("mass objective", report["objective"], -report["dry"] / (5000 if mode == "Optimize" else 525.2), 1e-10)
        close("launch epoch", report["X"][0], events[0]["jd"] - 2400000.5, 1e-8)
    else:
        close("coast objective", report["objective"], days * DAY / AU, 1e-9)


def state(event):
    return np.array([event[k] for k in ("x", "y", "z", "vx", "vy", "vz")])


def delta(event):
    return np.array([event[k] for k in ("dvx", "dvy", "dvz")])


def propagate(y, seconds):
    """Separate time-domain integration between impulse epochs."""
    if seconds == 0:
        return y.copy()

    def rhs(_, s):
        return np.r_[s[3:], -MU * s[:3] / norm(s[:3])**3]

    sol = solve_ivp(rhs, (0, seconds), y, method="DOP853", rtol=2e-13, atol=1e-12)
    require(sol.success, sol.message)
    return sol.y[:, -1]


def body_state(event):
    et = (event["jd"] - 2451545.0) * DAY
    return spice.spkezr(event["location"], et, "J2000", "NONE", "SUN")[0]


def check_closure(name, report, kernels):
    """Forward replay, including both sides of each shooting match point."""
    events = report["events"]
    start = events[0]
    errors = {"position_km": 0., "velocity_km_s": 0., "mass_kg": 0.}

    def compare(e, y, mass):
        diff = state(e) - y
        for key, value in zip(errors, (norm(diff[:3]), norm(diff[3:]), abs(e["mass"] - mass))):
            errors[key] = max(errors[key], number(value))

    if name == "circular_coast":
        speed = math.sqrt(MU/AU)
        close("epoch", start["jd"], 2454000.5, 1e-8)
        close("quarter period", (events[-1]["jd"]-start["jd"])*DAY, math.pi*AU/(2*speed), .001)
        for e in events:
            theta = (e["jd"]-start["jd"]) * DAY * speed / AU
            c, s = math.cos(theta), math.sin(theta)
            compare(e, np.array([AU*c, AU*s, 0, -speed*s, speed*c, 0]), 500)
        limits = (.03, 2e-8, .0001)
    else:
        with spice.KernelPool([str(p) for p in kernels]):
            replay_legs(name, report, compare)
        limits = (30., 5e-6, .002) if name == "mars_rendezvous" else (10., 2e-6, .002)
    for (key, value), limit in zip(errors.items(), limits):
        close(key, value, 0, limit)
    return errors


def replay_legs(name, report, compare):
    events = report["events"]
    start = events[0]
    require(start["location"] == "Earth" and events[-1]["location"] == "Mars", "Wrong endpoints")
    mass = 525.2
    if name == "mars_rendezvous":
        # Atlas V 401, April 2017 performance polynomial in C3. Recompute
        # before applying the free launch mass multiplier (X[4]).
        coeff = (3034.669922054189, -64.48021028098837, .3574690697626631,
                 -.001436080419863095, 2.5304020641252383e-5, -1.549419386562148e-7)
        c3 = report["X"][1] ** 2
        require(0 <= c3 <= 60, "Launch outside Atlas performance curve")
        mass = report["X"][4] * sum(a*c3**i for i, a in enumerate(coeff))
    y = body_state(start)
    y[3:] += delta(start)
    compare(start, y, mass)
    encounters = [e for e in events if e["location"] in ("Earth", "Venus", "Mars")]
    require(len(report["boundaries"]) == len(encounters), "Wrong boundary count")
    for e, boundary in zip(encounters, report["boundaries"]):
        residual = body_state(e) - boundary
        close("body position", norm(residual[:3]), 0, .03)
        close("body velocity", norm(residual[3:]), 0, 2e-8)
    close("departure C3", start["c3"], norm(delta(start))**2, 6e-6)
    close("departure speed", report["X"][1], norm(delta(start)), 1e-9)
    previous = start
    step = 0
    for e in events[1:]:
        dt = (e["jd"] - previous["jd"]) * DAY
        require(dt >= 0, "Decreasing epoch")
        y = propagate(y, dt)
        kind = e["type"]
        if kind == "chem_burn":
            dv = delta(e)
            close("chemical Isp", e["isp"], 320, 0)
            close("burn magnitude", e["magnitude"], norm(dv), 6e-6)
            y[3:] += dv
            mass *= math.exp(-1000 * norm(dv) / (320 * G0))
        elif kind == "upwr_flyby":
            require(e["location"] == "Venus" and e["altitude"] >= 300, "Invalid flyby")
            venus = body_state(e)
            incoming = y[3:] - venus[3:]
            outgoing = state(e)[3:] - venus[3:]
            close("flyby position", norm(venus[:3] - y[:3]), 0, 5)
            close("v-infinity", norm(incoming), norm(outgoing), 2e-6)
            angle = math.acos(np.dot(incoming, outgoing)/(norm(incoming)*norm(outgoing)))
            expected = 2*math.asin(1/(1+(6051.8+e["altitude"])*norm(incoming)**2/324858.592))
            close("flyby turn (rad)", angle, expected, 2e-6)
            y[3:] = state(e)[3:]
        compare(e, y, mass)
        if kind == "SFthrust":
            # Sims-Flanagan prints the pre-impulse state. Reconstruct the
            # bounded impulse and propellant independently from controls.
            control = np.array(report["X"][-60:]).reshape(20, 3)[step]
            step += 1
            seconds = report["X"][5] * DAY / 20
            close("step", e["step"] * DAY, seconds, .001)
            close("impulse magnitude", e["magnitude"], norm(delta(e)), 6e-6)
            close("control magnitude", report["F"][step], norm(control), 1e-9)
            close("Isp", e["isp"], 3000, 0)
            close("available thrust", e["thrust"], .25, 1e-6)
            close("available mass flow", e["mdot"], .25/(3000*G0), 1e-12)
            force = .25 * control
            close("thrust", norm(force - [e["tx"], e["ty"], e["tz"]]), 0, 1e-9)
            dv = force * seconds / (1000 * mass)
            close("bounded impulse", norm(dv - delta(e)), 0, 2e-7)
            y[3:] += dv
            mass -= norm(force)*seconds / (3000 * G0)
        previous = e
    arrival = body_state(events[-1])
    if name == "venus_flyby":
        arrival[3:] -= delta(events[-1])
    else:
        require(step == 20, "Expected 20 thrust steps")
    compare(events[-1], arrival, mass)
