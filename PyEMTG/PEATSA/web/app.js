"use strict";
const $ = (id) => document.getElementById(id);
const esc = (x) => String(x ?? "—").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const fmt = (v, n = 3) => (Number.isFinite(v) ? v.toFixed(n) : "—");
const label = (k) =>
  ({
    "MO.launch_window_open_date": "Window open · MJD",
    "MO.Journeys[0].initial_impulse_bounds[1]": "Launch v∞ limit · km/s",
  })[k] || k.replace(/^MO\./, "").replaceAll("_", " ");
const status = (r) =>
  r.error
    ? r.initial_source === "NASA"
      ? "Missing"
      : "Error"
    : !r.feasible
      ? "Infeasible"
      : r.converged
        ? "Converged"
        : "Feasible";
const badge = (r) =>
  '<span class="badge ' + (!r.feasible ? "bad" : r.converged ? "ok" : "") + '">' + status(r) + "</span>";
let data = boot.data,
  live,
  viewingLive = !boot.data,
  selected,
  rows = [],
  visible = [],
  columns = [];
let sort = "case",
  direction = 1;
const unique = (values) => Array.from(new Set(values)).sort((a, b) => a - b);
const bestFirst = (a, b) => (a.score - b.score) * (data.maximize ? -1 : 1) || a.round - b.round;
const value = (r, k) => (k === "outcome" ? status(r) : (r.coordinates[k] ?? r[k]));

function gridValues() {
  return [...$("axes").children]
    .map((row) => ({
      name: row.querySelector("select").value,
      values: row.querySelector("input").value,
      distance: row.querySelector("input[type=number]").value,
    }))
    .filter((axis) => axis.name);
}
function design() {
  $("axes").replaceChildren();
  $("design").hidden = !data.editable.length || data.saved || data.state === "Running";
  if ($("design").hidden) return;
  for (let i = 0; i < 2; i++) {
    const row = document.createElement("div");
    row.className = "row";
    row.innerHTML =
      "<label>Input " +
      (i + 1) +
      '<select><option value="">None</option></select></label>' +
      '<label>Values<input placeholder="e.g. 61041, 61071, 61101"></label>' +
      '<label>Seed distance<input type="number" step="any" min="0" value="0"></label>';
    for (const key of data.editable) row.querySelector("select").add(new Option(label(key), key));
    $("axes").append(row);
  }
  $("axes").oninput = () => {
    const count = gridValues().reduce(
      (n, axis) => n * axis.values.split(",").filter((x) => x.trim()).length,
      1,
    );
    $("size").textContent = count + (count === 1 ? " case" : " cases");
    $("state").textContent = "Planned runs · " + count * Number($("rounds").value);
  };
  $("rounds").oninput = $("axes").oninput;
  $("axes").oninput();
}
function init() {
  selected = undefined;
  $("round").innerHTML =
    '<option value="best">Best feasible per case</option>' +
    (data.source === "NASA archive" ? "" : '<option value="converged">Best converged</option>') +
    Array.from(
      { length: data.rounds },
      (_, i) => '<option value="' + i + '">Iteration ' + i + "</option>",
    ).join("");
  $("filter").value = $("status").value = "";
  $("archive").hidden = !boot.token || !boot.data;
  $("live").hidden = !boot.token;
  $("offline").hidden = !!boot.token;
  $("close").hidden = !boot.token;
  $("archive").classList.toggle("active", !viewingLive);
  $("live").classList.toggle("active", viewingLive);
  if (viewingLive) {
    for (const k of ["workers", "rounds", "policy"]) $(k).value = data[k];
    design();
  }
  render();
}

function render() {
  const archive = data.source === "NASA archive";
  const evm =
    data.axes.includes("MO.launch_window_open_date") &&
    data.axes.includes("MO.Journeys[0].initial_impulse_bounds[1]");
  const designing = viewingLive && !$("design").hidden;
  $("source").textContent =
    data.source +
    "   /   " +
    (designing
      ? "Study designer"
      : data.mode.replaceAll("_", " ") +
        "   /   " +
        data.cases +
        (data.cases === 1 ? " case" : " cases"));
  for (const el of [$("stats"), $("analysis"), $("download"), document.querySelector(".ledger")])
    el.hidden = designing;
  $("title").textContent = evm ? "Earth → Venus → Mars" : "Mission trade study";
  $("note").textContent = archive
    ? "143 of 144 reports recovered. Case 36 retains its first result. Historical feasibility is distinct from IPOPT convergence."
    : (data.initial === "NASA round 0" ? "Warm starts from NASA iteration 0. " : "") +
      "A feasible point can be retained even when the solver stops early.";
  $("controls").hidden = !viewingLive;
  $("error").hidden = true;
  if (viewingLive) {
    const running = data.state === "Running";
    $("state").textContent = data.state + " · " + data.rows.length + " / " + data.cases * data.rounds;
    $("progress").max = data.cases * data.rounds;
    $("progress").value = data.rows.length;
    if (designing) $("axes").oninput();
    $("start").hidden = running;
    $("start").disabled = !data.ready;
    $("start").textContent = data.state === "Ready" ? "Run campaign" : "Resume & verify";
    $("pause").hidden = !running;
    $("path").textContent = data.ready
      ? "Results  ·  " + data.output
      : "To enable live runs, launch the workspace with -e and the EMTG executable path.";
    for (const k of ["workers", "rounds", "policy"])
      $(k).disabled = running || (k !== "workers" && data.saved);
    if (data.error) showError(data.error);
  }
  const best = new Map();
  const strict = $("round").value === "converged";
  for (const r of data.rows) {
    if (strict && !(r.feasible && r.converged === true)) continue;
    const old = best.get(r.case);
    if (!old || !old.feasible || (r.feasible && bestFirst(r, old) < 0)) best.set(r.case, r);
  }
  rows =
    $("round").value === "best" || strict
      ? [...best.values()]
      : data.rows.filter((r) => r.round === +$("round").value);
  const feasible = rows.filter((r) => r.feasible).sort(bestFirst);
  const champion = feasible[0];
  const improvement = feasible.filter(
    (r) =>
      r.round &&
      data.rows.some((o) => o.case === r.case && o.round < r.round && o.feasible && bestFirst(r, o) < 0),
  );
  const stats = [
    [
      (strict ? "Best converged " : "Best feasible ") +
        (data.metric === "deterministic_delta_v" ? "Δv · km/s" : data.metric.replaceAll("_", " ")),
      fmt(champion?.score, 5),
    ],
    [strict ? "Converged cases" : "Feasible cases", feasible.length + " / " + data.cases],
    [
      archive ? "Available in view" : "Solver converged · all runs",
      archive
        ? rows.filter((r) => !r.error).length
        : data.rows.filter((r) => r.converged).length + " / " + data.rows.length,
    ],
    ["Improved since start", improvement.length],
  ];
  $("stats").innerHTML = stats
    .map(
      ([k, v]) =>
        '<div class="card"><small>' + esc(k) + '</small><div class="stat">' + esc(v) + "</div></div>",
    )
    .join("");
  $("download").disabled = !rows.length;
  if (!rows.some((r) => r.case === selected)) selected = (champion || rows[0])?.case;
  columns = [
    ["case", "Case"],
    ...data.axes.map((k) => [k, label(k)]),
    ["round", "Iteration"],
    ["score", "Objective"],
    ["mass", "Mass · kg"],
    ["flight_days", "Days"],
    ["seed", "Seed"],
    ["outcome", "Outcome"],
    ["reason", "Termination"],
  ];
  plot();
  inspect();
  table();
}

function plot() {
  const k = $("metric").value,
    values = rows.filter((r) => r.feasible && Number.isFinite(r[k])).map((r) => r[k]);
  const lo = Math.min(...values),
    hi = Math.max(...values);
  const number = (v) => (k === "violation" && Number.isFinite(v) ? v.toExponential(1) : fmt(v, 2));
  const palette = [
    "#e6f6ef",
    "#c4ebdf",
    "#96dace",
    "#72cbbc",
    "#42adab",
    "#2c899e",
    "#226697",
    "#1d497e",
    "#172e54",
  ];
  function cell(r) {
    if (!r) return "<span></span>";
    const available = r.feasible && Number.isFinite(r[k]);
    const idx = available ? Math.round((8 * (r[k] - lo)) / (hi - lo || 1)) : 0;
    const caption = "Case " + r.case + " · " + number(r[k]) + " · " + status(r);
    const style =
      "background:" +
      (available ? palette[idx] : "#fbefdf") +
      ";color:" +
      (idx >= 5 ? "white" : "#102c3f");
    return (
      '<button class="cell ' +
      (selected === r.case ? "selected" : "") +
      '" data-case="' +
      r.case +
      '" aria-label="' +
      caption +
      '" title="' +
      caption +
      '" style="' +
      style +
      '">' +
      (available ? number(r[k]) : "—") +
      "</button>"
    );
  }
  const [x, y] = data.axes,
    xs = unique(rows.map((r) => r.coordinates[x])),
    ys = unique(rows.map((r) => r.coordinates[y])).reverse();
  if ($("view").value === "plot" && values.length) {
    series(
      rows.filter((r) => r.feasible && Number.isFinite(r[k])),
      k,
      lo,
      hi,
      number,
    );
    return;
  }
  const points = new Map(rows.map((r) => [[r.coordinates[x], r.coordinates[y]].join("|"), r]));
  let chart;
  if (
    x &&
    y &&
    data.axes.length === 2 &&
    points.size === rows.length &&
    xs.length * ys.length <= rows.length * 4
  ) {
    const grid = ys
      .map((b) => "<b>" + esc(b) + "</b>" + xs.map((a) => cell(points.get([a, b].join("|")))).join(""))
      .join("");
    chart =
      '<div class="axis">' +
      esc(label(y)) +
      '</div><div id="grid" style="grid-template-columns:28px repeat(' +
      xs.length +
      ',minmax(50px,1fr))">' +
      grid +
      "<span></span>" +
      xs.map((a) => "<b>" + esc(a) + "</b>").join("") +
      '</div><div class="axis x">' +
      esc(label(x)) +
      "</div>";
  } else {
    chart =
      '<div id="grid" style="grid-template-columns:repeat(auto-fit,minmax(72px,1fr))">' +
      rows
        .map((r) => "<div>" + cell(r) + "<br>" + esc(x ? r.coordinates[x] : "Case " + r.case) + "</div>")
        .join("") +
      "</div>" +
      (x ? '<div class="axis x">' + esc(label(x)) + "</div>" : "");
  }
  $("plot").innerHTML = rows.length
    ? chart
    : '<p class="muted">No results in this view yet.</p>';
  $("legend").innerHTML = values.length
    ? number(lo) +
      '<span class="gradient"></span>' +
      number(hi) +
      '<span class="grow"></span>Select a cell for details'
    : "No feasible values to plot";
}

function series(points, k, lo, hi, number) {
  const [axis, group] = data.axes;
  const x = (r) => Number(r.coordinates[axis] ?? r.case);
  const X = unique(points.map(x)),
    start = X[0],
    end = X.at(-1);
  const px = (r) => (end === start ? 420 : 78 + (690 * (x(r) - start)) / (end - start));
  if (lo === hi) {
    const margin = Math.abs(lo) * 0.02 || 1;
    lo -= margin;
    hi += margin;
  }
  const py = (r) => (lo === hi ? 172 : 304 - (260 * (r[k] - lo)) / (hi - lo));
  const colors = ["#087e76", "#d55e00", "#3766af", "#9c4ba0", "#548023", "#23657b"];
  let svg =
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 808 396" style="display:block;min-width:540px;font:13px sans-serif;fill:#435975;background:white">';
  svg += '<text x="12" y="18">' + esc($("metric").selectedOptions[0].textContent) + "</text>";
  for (let i = 0; i <= 5; i++) {
    const y = 304 - i * 52;
    svg +=
      '<path stroke="#dce4eb" d="M78 ' +
      y +
      'H768"/><text text-anchor="end" x="71" y="' +
      (y + 4) +
      '">' +
      number(lo + ((hi - lo) * i) / 5) +
      "</text>";
  }
  const labels =
    X.length <= 10 ? X : Array.from({ length: 7 }, (_, i) => start + ((end - start) * i) / 6);
  for (const tick of labels) {
    const pos = end === start ? 420 : 78 + (690 * (tick - start)) / (end - start);
    svg += '<text text-anchor="middle" x="' + pos + '" y="326">' + Number(tick.toFixed(3)) + "</text>";
  }
  svg += '<text x="420" y="356" text-anchor="middle">' + esc(axis ? label(axis) : "Case") + "</text>";
  const grouped = group && data.axes.length === 2;
  const groups = grouped ? unique(points.map((r) => r.coordinates[group])) : [0];
  let legend = grouped ? esc(label(group)) : "Feasible cases";
  groups.forEach((g, i) => {
    const color = colors[i % colors.length];
    const line = points.filter((r) => !grouped || r.coordinates[group] === g).sort((a, b) => x(a) - x(b));
    if (grouped) legend += '<tspan fill="' + color + '">  ● ' + esc(g) + " </tspan>";
    if (data.axes.length <= 2 && unique(line.map(x)).length === line.length) {
      svg +=
        '<polyline fill="none" stroke="' +
        color +
        '" stroke-width="1.6" points="' +
        line.map((r) => px(r) + "," + py(r)).join(" ") +
        '"/>';
    }
    for (const r of line) {
      svg +=
        '<circle role="button" tabindex="0" data-case="' +
        r.case +
        '" cx="' +
        px(r) +
        '" cy="' +
        py(r) +
        '" r="5" fill="' +
        color +
        '" stroke="' +
        (selected === r.case ? "#f5981d" : "white") +
        '" stroke-width="2" style="cursor:pointer"><title>Case ' +
        r.case +
        " · " +
        number(r[k]) +
        "</title></circle>";
    }
  });
  svg += '<text x="78" y="383">' + legend + "</text>";
  $("plot").innerHTML = svg + "</svg>";
  $("legend").innerHTML =
    'Only feasible results are plotted.<span class="grow"></span><button id="svg">Save SVG ↓</button>';
  $("svg").onclick = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([$("plot").innerHTML], { type: "image/svg+xml" }));
    a.download = "peatsa-" + k + ".svg";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
}

function inspect() {
  const r = rows.find((r) => r.case === selected);
  if (!r) {
    $("inspect").textContent = "Case details";
    return;
  }
  const previous = data.rows.find((a) => a.case === selected && a.round === 0);
  const fields = [
    ...Object.entries(r.coordinates).map(([k, v]) => [label(k), v]),
    ["Objective", fmt(r.score, 6)],
    ["Δv · km/s", fmt(r.delta_v, 5)],
    ["Final mass · kg", fmt(r.mass)],
    ["Flight · days", fmt(r.flight_days, 2)],
    ["C3 · km²/s²", fmt(r.c3)],
    ["Violation", r.violation?.toExponential(3)],
    ["Iterations", r.iterations],
  ];
  if (r.round && previous?.feasible && r.feasible)
    fields.push(["Δ objective", fmt(r.score - previous.score, 6)]);
  const seed =
    r.seed == null
      ? esc(r.initial_source)
      : '<button id="parent">Case ' + r.seed + " · iteration " + r.seed_round + "</button>";
  $("inspect").innerHTML =
    '<div class="eyebrow">Iteration ' +
    r.round +
    '</div><div class="row split"><h2>Case ' +
    r.case +
    "</h2>" +
    badge(r) +
    "</div><dl>" +
    fields.map(([k, v]) => "<div><dt>" + esc(k) + "</dt><dd>" + esc(v) + "</dd></div>").join("") +
    "<div><dt>Seed</dt><dd>" +
    seed +
    "</dd></div></dl><small>" +
    esc(r.error || [r.reason, r.source].filter(Boolean).join(" · ") || "Historical report") +
    "</small><small>" +
    esc(r.filename || r.folder) +
    "</small>";
  if ($("parent"))
    $("parent").onclick = () => {
      selected = r.seed;
      $("round").value = r.seed_round;
      render();
    };
}

function table() {
  const q = $("filter").value.trim().toLowerCase();
  visible = rows.filter(
    (r) =>
      (!$("status").value || status(r) === $("status").value) &&
      ("case " + r.case + " " + status(r) + " " + (r.reason || "")).toLowerCase().includes(q),
  );
  visible.sort((a, b) => {
    const x = value(a, sort),
      y = value(b, sort);
    return (
      direction * (typeof x === "string" ? x.localeCompare(y || "") : (x ?? Infinity) - (y ?? Infinity))
    );
  });
  $("count").textContent = " · " + visible.length;
  $("head").innerHTML =
    "<tr>" +
    columns
      .map(
        ([k, n], i) =>
          '<th><button data-sort="' +
          i +
          '">' +
          esc(n) +
          (sort === k ? (direction === 1 ? " ↑" : " ↓") : "") +
          "</button></th>",
      )
      .join("") +
    "</tr>";
  $("results").innerHTML = visible
    .map(
      (r) =>
        '<tr data-case="' +
        r.case +
        '" class="' +
        (r.case === selected ? "active" : "") +
        '">' +
        columns
          .map(([k]) => {
            const v = value(r, k);
            return (
              "<td>" +
              (k === "case"
                ? "<button>Case " + v + "</button>"
                : k === "outcome"
                  ? badge(r)
                  : esc(typeof v === "number" && !Number.isInteger(v) ? fmt(v, 4) : v)) +
              "</td>"
            );
          })
          .join("") +
        "</tr>",
    )
    .join("");
}
document.addEventListener("click", (event) => {
  const el = event.target.closest("[data-case],[data-sort]");
  if (!el) return;
  if (el.dataset.sort) {
    const k = columns[el.dataset.sort][0];
    direction = k === sort ? -direction : 1;
    sort = k;
    table();
    $("head").querySelectorAll("button")[el.dataset.sort].focus();
  } else {
    selected = +el.dataset.case;
    document
      .querySelectorAll("[data-case]")
      .forEach((n) =>
        n.classList.toggle(n.tagName === "TR" ? "active" : "selected", +n.dataset.case === selected),
      );
    document
      .querySelectorAll("circle[data-case]")
      .forEach((n) => n.setAttribute("stroke", +n.dataset.case === selected ? "#f5981d" : "white"));
    inspect();
  }
});
document.addEventListener("keydown", (e) => {
  if (e.target.matches("circle[data-case]") && ["Enter", " "].includes(e.key)) {
    e.preventDefault();
    e.target.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  }
});
$("round").onchange = render;
$("metric").onchange = $("view").onchange = plot;
$("filter").oninput = table;
$("status").onchange = table;
$("download").onclick = () => {
  const fields = [...columns, ["feasible", "Feasible"], ["converged", "Converged"],
    ["optimality", "Optimality"], ["source", "Source"], ["code", "Solver code"]];
  const csv = [fields.map((c) => c[1]), ...visible.map((r) => fields.map(([k]) => value(r, k)))]
    .map((row) => row.map((x) => '"' + String(x ?? "").replaceAll('"', '""') + '"').join(","))
    .join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  a.download = "peatsa-cases.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
function showError(message) {
  $("error").hidden = false;
  $("error").textContent = message;
}
async function request(path, body) {
  const r = await fetch("/" + path, {
    headers: { "X-PEATSA": boot.token },
    method: body ? "POST" : "GET",
    body: JSON.stringify(body),
  });
  if (!r.ok) throw Error((await r.json()).error);
  return r.json();
}
let timer;
async function refresh(reset = false) {
  clearTimeout(timer);
  try {
    live = await request("status");
    if (viewingLive) {
      data = live;
      if (reset) init();
      else render();
    }
    if (live.state === "Running") timer = setTimeout(() => refresh(), 1100);
  } catch (e) {
    showError(e.message);
  }
}
$("controls").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await request("start", {
      workers: +$("workers").value,
      rounds: +$("rounds").value,
      policy: $("policy").value,
      grid: gridValues(),
    });
    await refresh(true);
  } catch (err) {
    showError(err.message);
  }
};
$("pause").onclick = async () => {
  try {
    await request("pause", {});
    await refresh();
  } catch (e) {
    showError(e.message);
  }
};
$("archive").onclick = () => {
  viewingLive = false;
  data = boot.data;
  init();
};
$("live").onclick = () => {
  viewingLive = true;
  refresh(true);
};
$("close").onclick = async () => {
  if (!confirm("Close this workspace and pause any active run? Completed cases are saved.")) return;
  clearTimeout(timer);
  await request("close", {});
  document.querySelector("main").innerHTML = "<h1>Workspace closed</h1><p>You can close this tab.</p>";
  for (const button of document.querySelectorAll("header button")) button.hidden = true;
};
if (boot.data) init();
else refresh(true);
