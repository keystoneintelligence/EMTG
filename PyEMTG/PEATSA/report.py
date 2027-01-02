"""Portable reports and per-round incumbent summaries."""
import csv
import io
import json
from pathlib import Path

from .campaign import atomic, frontier, save, validate_outcome


def snapshot(plan, rows, source):
    rows = list(rows)
    for row in rows:
        validate_outcome(row)
    return dict(source=source, metric=plan.metric, maximize=plan.maximize, cases=len(plan.cases),
                initial=plan.cases[0].initial_source,
                rounds=plan.rounds, mode=plan.mode.name, axes=list(plan.cases[0].coordinates),
                rows=[{k: v for k, v in row.items() if k not in ("labels", "vector", "artifacts")}
                      for row in rows])


def publish(root, plan, rows, source):
    root = Path(root)
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    data = snapshot(plan, rows, source)
    save(root / "summary.json", data)
    history = []
    for iteration in sorted({r["round"] for r in rows}):
        current = {r["case"]: r for r in rows if r["round"] == iteration}
        best = frontier((r for r in rows if r["round"] <= iteration), plan.maximize)
        history.append([iteration, len(current), sum("error" not in r for r in current.values()),
                        sum(r["feasible"] for r in current.values()), len(best),
                        sum(r["round"] == iteration for r in best.values())])
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(["Folder", "Filename", "Mission Name", "PEATSA objective", "Final Mass [kg]",
                         "Flight Time [years]", "Feasibility", "Best iteration", "Seed case",
                         "Feasible", "Converged", "Termination", "Current error", "Optimality", "Source",
                         "Solver code", *data["axes"]])
        for i, attempt in sorted(current.items()):
            r = best.get(i, attempt)
            writer.writerow([r["folder"], r.get("filename"), f"TradeStudy_Case{i}", r.get("score"),
                             r.get("mass"), r.get("flight_days", 0) / 365.25 if r.get("flight_days") else "",
                             r.get("violation"), r["round"], r["seed"], r["feasible"], r.get("converged"),
                             r.get("reason"), attempt.get("error"), r.get("optimality"), r.get("source"),
                             r.get("code"), *[r["coordinates"].get(k) for k in data["axes"]]])
        atomic(docs / f"Iteration{iteration}.csv", buf.getvalue())
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(zip(*[["Iteration", "Cases Run", "Cases Finished", "Feasible this iteration",
                                     "Feasible to date", "New or improved"], *history]))
    atomic(docs / "PEATSAhistory.csv", buf.getvalue())
    atomic(root / "index.html", page(data))


def page(data, token=""):
    assets = Path(__file__).parent / "web"
    template = (assets / "index.html").read_text(encoding="utf-8")
    payload = json.dumps(dict(data=data, token=token), allow_nan=False).replace("<", "\\u003c")
    return (template.replace("/*CSS*/", (assets / "style.css").read_text(encoding="utf-8"))
            .replace("/*JS*/", (assets / "app.js").read_text(encoding="utf-8"))
            .replace("/*DATA*/", payload))
