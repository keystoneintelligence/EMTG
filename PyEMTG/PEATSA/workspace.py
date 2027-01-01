"""Local browser workspace. No uploaded paths, scripts or executable selection over HTTP."""
from __future__ import annotations

from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from threading import Event, Lock, Thread
import webbrowser

from PyEMTG.OuterLoop.canonical import content_hash

from .campaign import run
from .report import page, snapshot
from .studies import design, editable_axes


class Workspace:
    def __init__(self, plan, reference, engine, output, workers, template=None):
        self.template = template
        self.axes = list(editable_axes(template)) if template else []
        self.grid = None
        self.plan = plan
        self.reference = reference
        self.engine = engine
        self.output = Path(output).resolve()
        self.workers = workers
        self.lock = Lock()
        self.stop = Event()
        self.idle = Event()
        self.idle.set()
        self.rows = []
        self.error = ""
        self.state = "Ready"
        manifest = self.output / "campaign.json"
        if self.output.exists() and not manifest.exists() and any(self.output.iterdir()):
            raise ValueError("Choose an empty folder or a saved PEATSA campaign.")
        if manifest.exists():
            identity = json.loads(manifest.read_text(encoding="utf-8"))
            if template:
                self.grid = identity.get("grid", [])
                plan = design(template, self.grid)
            self.plan = replace(plan, rounds=identity["rounds"], policy=identity["policy"])
            if identity["plan"] != content_hash(self.plan):
                raise ValueError("This output belongs to another study")
            if engine and identity["inputs"] != engine.identity():
                raise ValueError("Campaign, solver or inputs changed. Choose a new output directory.")
            summary = self.output / "summary.json"
            if summary.exists():
                self.rows = json.loads(summary.read_text(encoding="utf-8"))["rows"]
            self.state = "Saved"

    def status(self):
        with self.lock:
            data = snapshot(self.plan, sorted(self.rows, key=lambda r: (r["round"], r["case"])), "IPOPT")
            return dict(data, state=self.state, error=self.error, ready=self.engine is not None,
                        editable=self.axes, grid=self.grid,
                        saved=(self.output / "campaign.json").exists(),
                        workers=self.workers, policy=self.plan.policy, output=str(self.output))

    def start(self, values):
        with self.lock:
            if not self.engine or self.state == "Running":
                raise ValueError("No engine available or campaign already active")
            workers, rounds = int(values["workers"]), int(values["rounds"])
            if not 1 <= workers <= 32 or not 1 <= rounds <= 100:
                raise ValueError("Use 1–32 workers and 1–100 rounds")
            resume = (self.output / "campaign.json").is_file()
            base = self.plan
            if self.template and not resume:
                grid = values.get("grid", [])
                base = design(self.template, grid)
                self.grid = grid
            plan = replace(base, rounds=rounds, policy=values["policy"])
            if resume and plan != self.plan:
                raise ValueError("Resume with the original run settings")
            self.stop.clear()
            self.idle.clear()
            self.plan, self.workers = plan, workers
            self.rows, self.error, self.state = [], "", "Running"

        def progress(row):
            with self.lock:
                self.rows.append(row)

        def execute():
            try:
                run(plan, self.engine, self.output, workers=workers, resume=resume,
                    cancel=self.stop, progress=progress, grid=self.grid)
                with self.lock:
                    self.state = "Paused" if self.stop.is_set() else "Complete"
            except Exception as exc:
                with self.lock:
                    self.error = str(exc)
                    self.state = "Stopped"
            finally:
                self.idle.set()
        Thread(target=execute, daemon=False).start()


def server(workspace):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, status, body, kind="application/json"):
            encoded = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src data:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self):
            if self.headers.get("Host") != address:
                return self.send_error(403)
            if self.path == "/" + token:
                return self.respond(200, page(workspace.reference, token), "text/html")
            if self.path == "/status" and self.headers.get("X-PEATSA") == token:
                return self.respond(200, json.dumps(workspace.status()))
            self.send_error(404)

        def do_POST(self):
            if (self.headers.get("Host") != address or self.headers.get("Origin") != "http://" + address
                    or self.headers.get("X-PEATSA") != token):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    raise ValueError("Invalid request size")
                values = json.loads(self.rfile.read(size))
                if self.path == "/start":
                    workspace.start(values)
                elif self.path == "/pause":
                    workspace.stop.set()
                elif self.path == "/close":
                    workspace.stop.set()
                    Thread(target=self.server.shutdown).start()
                else:
                    return self.send_error(404)
                self.respond(200, "{}")
            except (KeyError, ValueError, TypeError) as exc:
                self.respond(400, json.dumps({"error": str(exc)}))

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    address = f"127.0.0.1:{http.server_port}"
    return http, f"http://{address}/{token}"


def serve(workspace, open_browser=True):
    http, url = server(workspace)
    with http:
        print(f"Open {url}   (Ctrl+C to close)", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            workspace.stop.set()
        finally:
            workspace.idle.wait()
