"""Zero-dependency loopback HTTP + SSE server for Cognitive Pulse 3D Visualizer."""

import json
import mimetypes
import queue
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from cognitive_pulse_viz.protocol import DEFAULT_DISCLAIMER
from cognitive_pulse_viz.store import CognitivePulseStore, get_default_store

WEB_ROOT = Path(__file__).resolve().parent / "web"

ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_EXTRA_MIME = {
    ".mjs": "application/javascript; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".obj": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
}


def _safe_resolve_under(base_dir: Path, rel_path: str) -> Optional[Path]:
    clean = rel_path.lstrip("/\\")
    if not clean:
        return None
    candidate = (base_dir / clean).resolve()
    root = base_dir.resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    return candidate


class VisualizerServer:
    """Thread-safe local HTTP + SSE server serving the 3D UI and event API."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8134,
        store: Optional[CognitivePulseStore] = None,
        mesh_dir: Optional[Path] = None,
        web_root: Path = WEB_ROOT,
        allow_non_loopback: bool = False,
    ) -> None:
        if not allow_non_loopback and host not in ALLOWED_LOOPBACK_HOSTS:
            raise ValueError(
                f"Refusing to bind non-loopback host {host!r} without allow_non_loopback=True."
            )
        self.host = host
        self.requested_port = port
        self.store = store or get_default_store()
        self.mesh_dir = Path(mesh_dir).resolve() if mesh_dir else None
        self.web_root = Path(web_root).resolve()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    @property
    def port(self) -> int:
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self.requested_port

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    @property
    def is_running(self) -> bool:
        return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    def _mesh_manifest(self) -> Dict[str, Any]:
        if not self.mesh_dir or not self.mesh_dir.is_dir():
            return {"mode": "procedural", "files": [], "notice": "MIT procedural dual-hemisphere shell"}
        found: List[Dict[str, str]] = []
        for fname, label in (("lh.pial.obj", "Left Hemisphere"), ("rh.pial.obj", "Right Hemisphere")):
            p = _safe_resolve_under(self.mesh_dir, fname)
            if p is not None:
                found.append({"url": f"/api/mesh/{fname}", "label": label, "name": fname})
        if not found:
            for p in sorted(self.mesh_dir.glob("*.obj"))[:4]:
                found.append({"url": f"/api/mesh/{p.name}", "label": p.stem, "name": p.name})
        return {
            "mode": "byo_obj" if found else "procedural",
            "files": found,
            "notice": (
                "User-supplied local OBJ meshes (license governed by mesh author)"
                if found
                else "MIT procedural dual-hemisphere shell"
            ),
        }

    def start(self) -> str:
        if self.is_running:
            return self.url

        server_ref = self
        self._stop_event.clear()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send_cors(self) -> None:
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")

            def _send_json(self, status: int, data: Any) -> None:
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return None, "Invalid Content-Length"
                if length <= 0 or length > 262144:
                    return None, "Payload empty or exceeds 256 KB limit"
                raw = self.rfile.read(length)
                try:
                    obj = json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    return None, f"Invalid JSON: {exc}"
                if not isinstance(obj, dict):
                    return None, "JSON root must be an object"
                return obj, None

            def do_OPTIONS(self) -> None:
                self.send_response(HTTPStatus.NO_CONTENT)
                self._send_cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                qs = parse_qs(parsed.query)
                thread_id = (qs.get("threadId") or [""])[0]
                after = (qs.get("after") or [""])[0]

                if path in ("/api/health", "/api/mine/health"):
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "url": server_ref.url,
                            "shell": server_ref._mesh_manifest(),
                            "disclaimer": DEFAULT_DISCLAIMER,
                        },
                    )
                    return

                if path == "/api/mesh/manifest":
                    self._send_json(HTTPStatus.OK, server_ref._mesh_manifest())
                    return

                if path.startswith("/api/mesh/"):
                    fname = path[len("/api/mesh/") :]
                    if not server_ref.mesh_dir or not fname.lower().endswith(".obj"):
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "No local OBJ mesh configured"})
                        return
                    target = _safe_resolve_under(server_ref.mesh_dir, fname)
                    if target is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Mesh file not found"})
                        return
                    self._serve_file(target)
                    return

                if path in ("/api/state", "/api/mine/state"):
                    self._send_json(HTTPStatus.OK, server_ref.store.get_state(thread_id=thread_id, after=after))
                    return

                if path in ("/api/runs", "/api/mine/runs"):
                    self._send_json(HTTPStatus.OK, server_ref.store.get_runs(thread_id=thread_id))
                    return

                if path in ("/api/stream", "/api/mine/stream"):
                    self._serve_sse(thread_id=thread_id, after=after)
                    return

                rel = "index.html" if path in ("/", "/index.html", "/mine", "/mine/") else path.lstrip("/")
                if rel.startswith("mine/"):
                    rel = rel[len("mine/") :]
                target = _safe_resolve_under(server_ref.web_root, rel)
                if target is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Not found: {path}"})
                    return
                self._serve_file(target)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                body, err = self._read_json()
                if err or body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": err or "Bad request"})
                    return

                try:
                    if path in ("/api/event", "/api/mine/event"):
                        if isinstance(body.get("events"), list):
                            emitted = server_ref.store.emit_batch(
                                body["events"],
                                default_thread_id=str(body.get("threadId") or "default"),
                                default_source=str(body.get("source") or "http"),
                            )
                            self._send_json(HTTPStatus.OK, {"ok": True, "count": len(emitted), "events": emitted})
                        else:
                            evt = server_ref.store.emit_pulse(body, default_source=str(body.get("source") or "http"))
                            self._send_json(HTTPStatus.OK, {"ok": True, "event": evt})
                        return

                    if path in ("/api/ask", "/api/mine/ask"):
                        evt = server_ref.store.start_run(
                            str(body.get("text") or ""),
                            thread_id=str(body.get("threadId") or "default"),
                            source=str(body.get("source") or "user"),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "event": evt})
                        return

                    if path in ("/api/mark", "/api/mine/mark"):
                        rec = server_ref.store.add_mark(
                            str(body.get("node") or ""),
                            str(body.get("text") or ""),
                            thread_id=str(body.get("threadId") or "default"),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "mark": rec})
                        return

                    if path in ("/api/suppress", "/api/mine/suppress"):
                        evt = server_ref.store.suppress(
                            reason=str(body.get("reason") or "safety_pause"),
                            note=str(body.get("note") or ""),
                            thread_id=str(body.get("threadId") or "default"),
                            source=str(body.get("source") or "guardrail"),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "event": evt})
                        return
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {path}"})

            def _serve_file(self, target: Path) -> None:
                data = target.read_bytes()
                ctype = _EXTRA_MIME.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                self.send_response(HTTPStatus.OK)
                self._send_cors()
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(data)

            def _serve_sse(self, *, thread_id: str, after: str) -> None:
                self.send_response(HTTPStatus.OK)
                self._send_cors()
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                sub = server_ref.store.subscribe()
                try:
                    state = server_ref.store.get_state(thread_id=thread_id, after=after)
                    if state.get("gap"):
                        self.wfile.write(b"event: gap\ndata: {}\n\n")
                    for evt in state.get("recent", []):
                        payload = f"data: {json.dumps(evt, ensure_ascii=False)}\n\n".encode("utf-8")
                        self.wfile.write(payload)
                    self.wfile.flush()

                    while not server_ref._stop_event.is_set():
                        try:
                            evt = sub.get(timeout=0.5)
                        except queue.Empty:
                            self.wfile.write(b": heartbeat\n\n")
                            self.wfile.flush()
                            continue
                        if thread_id and evt.get("threadId") != thread_id:
                            continue
                        payload = f"data: {json.dumps(evt, ensure_ascii=False)}\n\n".encode("utf-8")
                        self.wfile.write(payload)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return
                finally:
                    server_ref.store.unsubscribe(sub)

        class ReusableThreadingHTTPServer(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._httpd = ReusableThreadingHTTPServer((self.host, self.requested_port), Handler)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.2},
            name="cognitive-pulse-viz-http",
            daemon=True,
        )
        self._thread.start()
        return self.url

    def stop(self) -> None:
        self._stop_event.set()
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            finally:
                self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


import sys

_SERVER_ATTR = "_cognitive_pulse_viz_default_server"
_DEFAULT_SERVER_LOCK = threading.Lock()


def get_default_server() -> Optional[VisualizerServer]:
    with _DEFAULT_SERVER_LOCK:
        return getattr(sys, _SERVER_ATTR, None)


def start_visualizer_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8134,
    mesh_dir: Optional[Path] = None,
    store: Optional[CognitivePulseStore] = None,
) -> VisualizerServer:
    """Start or reuse the process-wide default loopback visualizer server."""
    with _DEFAULT_SERVER_LOCK:
        existing = getattr(sys, _SERVER_ATTR, None)
        if existing is not None and existing.is_running:
            return existing
        srv = VisualizerServer(
            host=host,
            port=port,
            mesh_dir=mesh_dir,
            store=store or get_default_store(),
        )
        srv.start()
        setattr(sys, _SERVER_ATTR, srv)
        return srv
