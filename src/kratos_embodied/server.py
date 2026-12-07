"""Token-protected local workbench HTTP API. All mission execution is builtin simulation."""

from __future__ import annotations

import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .operations import Operations
from .security import AccessPolicy

ASSETS = Path(__file__).parent / "web"


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address,
        operations: Operations,
        token: str | None = None,
        autostep: bool = True,
    ):
        self.operations = operations
        self.token = token or secrets.token_urlsafe(32)
        self.access = AccessPolicy(
            self.token,
            Path(os.environ["KRATOS_AUTH_FILE"])
            if os.environ.get("KRATOS_AUTH_FILE")
            else None,
        )
        self.public_origin = os.environ.get("KRATOS_PUBLIC_ORIGIN", "")
        if self.public_origin:
            parsed = urlsplit(self.public_origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Invalid configured public origin")
        self.stopping = threading.Event()
        self.worker: threading.Thread | None = None
        super().__init__(address, DashboardHandler)
        if autostep:
            operations.store.recover()
            operations.fleets.recover()
            self.worker = threading.Thread(target=self._run_simulation, daemon=True)
            self.worker.start()

    def _run_simulation(self):
        while not self.stopping.wait(0.15):
            for state in self.operations.store.active():
                if self.stopping.is_set():
                    return
                if state["status"] == "running":
                    try:
                        self.operations.store.step(state["id"])
                    except (ValueError, OSError):
                        # Pause rather than repeatedly retrying a failed simulation tick.
                        with self.operations.store.lock:
                            latest = self.operations.store.get(state["id"])
                            if latest["status"] == "running":
                                latest.update(
                                    status="failed", outcome="simulation_tick_error"
                                )
                                self.operations.store._save(latest, "failed")

            for state in self.operations.fleets.active():
                if state["status"] == "running":
                    try:
                        self.operations.fleets.step(state["id"])
                    except (ValueError, OSError):
                        with self.operations.store.lock:
                            latest = self.operations.fleets.get(state["id"])
                            if latest["status"] == "running":
                                latest.update(
                                    status="failed", fault="execution_validation_error"
                                )
                                self.operations.fleets._save(latest)

    def server_close(self):
        self.stopping.set()
        if self.worker:
            self.worker.join(timeout=5)
        super().server_close()


class DashboardHandler(BaseHTTPRequestHandler):
    server: DashboardServer
    protocol_version = "HTTP/1.0"
    timeout = 10

    def log_message(self, format, *args):
        pass  # Never log request bodies or bearer tokens.

    def reply(self, code: int, body, content_type: str = "application/json"):
        data = (
            json.dumps(body, allow_nan=False).encode()
            if content_type == "application/json"
            else body
        )
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'",
        )
        self.end_headers()
        self.wfile.write(data)

    def host_allowed(self) -> bool:
        host = self.headers.get("Host", "")
        try:
            hostname = urlsplit("http://" + host).hostname or ""
        except ValueError:
            return False
        return (
            hostname
            in {
                "localhost",
                "127.0.0.1",
                "0.0.0.0",
                "::1",
                str(self.server.server_address[0]),
            }
            or hostname.endswith(".e2b.app")
            or (
                bool(self.server.public_origin)
                and hostname == urlsplit(self.server.public_origin).hostname
            )
        )

    def do_GET(self):
        if not self.host_allowed():
            return self.reply(403, {"error": "Host not allowed"})
        path = urlsplit(self.path).path
        if path == "/health":
            return self.reply(
                200, {"ok": True, "backend": "builtin_grid", "simulation_only": True}
            )
        asset = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
        }.get(path)
        if asset:
            return self.reply(200, (ASSETS / asset[0]).read_bytes(), asset[1])
        self.reply(404, {"error": "Not found"})

    def do_POST(self):
        if not self.host_allowed():
            return self.reply(403, {"error": "Host not allowed"})
        if urlsplit(self.path).path != "/api/rpc":
            return self.reply(404, {"error": "Not found"})
        supplied = self.headers.get("Authorization", "")
        principal = (
            self.server.access.identify(supplied[7:])
            if supplied.startswith("Bearer ")
            else None
        )
        if principal is None:
            return self.reply(401, {"error": "Valid dashboard access token required"})
        origin = self.headers.get("Origin")
        if origin:
            try:
                origin_host = urlsplit(origin).netloc
            except ValueError:
                return self.reply(403, {"error": "Invalid origin"})
            if origin_host != self.headers.get("Host"):
                return self.reply(
                    403, {"error": "Cross-origin requests are not allowed"}
                )
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 131072:
                return self.reply(413, {"error": "Request body must be 1–131072 bytes"})
            if self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "Use application/json"})
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or set(body) - {"operation", "arguments"}:
                raise ValueError("Expected operation and arguments")
            operation = body.get("operation")
            if not isinstance(operation, str):
                raise ValueError("operation must be a string")
            if not self.server.access.allowed(principal, operation):
                return self.reply(
                    403, {"error": "Operation not permitted for this role"}
                )
            result = (
                principal
                if operation == "identity"
                else self.server.operations.call(operation, body.get("arguments", {}))
            )
            self.reply(200, {"result": result})
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.reply(400, {"error": str(exc)})


def serve_dashboard(operations: Operations, host: str = "0.0.0.0", port: int = 8080):
    configured_token = os.environ.get("KRATOS_BOOTSTRAP_TOKEN", "")
    if os.environ.get("KRATOS_BOOTSTRAP_TOKEN_FILE"):
        configured_token = (
            Path(os.environ["KRATOS_BOOTSTRAP_TOKEN_FILE"]).read_text().strip()
        )
    if configured_token and len(configured_token) < 32:
        raise ValueError("Configured bootstrap token must be at least 32 characters")
    server = DashboardServer((host, port), operations, token=configured_token or None)
    actual_port = server.server_address[1]
    if configured_token:
        print(
            f"Kratos simulation dashboard on port {actual_port}; operator-configured bootstrap token is not printed",
            flush=True,
        )
    else:
        print(
            f"Kratos simulation dashboard: http://localhost:{actual_port}/#token={server.token}",
            flush=True,
        )
    print(
        "For a remote preview, append the same #token fragment to its HTTPS URL. No hardware is connected.",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
