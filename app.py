import http.client
import json
import mimetypes
import os
import re
import socket
import subprocess
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

WORKSPACE = os.environ.get("WORKSPACE", "/workspace")
CADDY_CONTAINER = os.environ.get("CADDY_CONTAINER", "").strip()
TITLE = os.environ.get("TITLE", "logs")
PORT = int(os.environ.get("PORT", "8000"))
GH_TOKEN_FILE = os.environ.get("GH_TOKEN_FILE", "").strip()
STATIC_DIR = Path(__file__).parent / "static"

SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules"}
REQ_RE = re.compile(r'"(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+([^"]+)\s+HTTP/[^"]+"\s+(\d{3})')

DEFAULT_SERVICES = [
    {"id": "app", "container": "app", "dir": ".", "path_prefix": "/"},
]


def load_services() -> list[dict]:
    """Load service definitions from SERVICES_JSON or SERVICES_FILE."""
    raw = os.environ.get("SERVICES_JSON", "").strip()
    if not raw:
        cfg_file = os.environ.get("SERVICES_FILE", "").strip()
        if cfg_file and os.path.isfile(cfg_file):
            with open(cfg_file, "r", encoding="utf-8") as f:
                raw = f.read()
    if raw:
        items = json.loads(raw)
        if isinstance(items, list) and items:
            return items
    return DEFAULT_SERVICES


SERVICE_LIST = load_services()
SERVICES = {s["id"]: s["container"] for s in SERVICE_LIST}
SERVICE_FILTERS = {s["id"]: re.compile(s["filter"], re.I) for s in SERVICE_LIST if s.get("filter")}
REPO_DIRS = {s["id"]: s["dir"] for s in SERVICE_LIST if s.get("dir")}
PATH_PREFIXES = [(s["id"], s["path_prefix"].rstrip("/")) for s in SERVICE_LIST if s.get("path_prefix")]

deploy_lock = threading.Lock()
deploy_state = {"running": False, "service": None, "status": "idle", "output": ""}


def read_gh_token() -> str:
    """Read GH_TOKEN from environment or optional env file."""
    token = os.environ.get("GH_TOKEN", "").strip()
    if token:
        return token
    if GH_TOKEN_FILE and os.path.isfile(GH_TOKEN_FILE):
        try:
            with open(GH_TOKEN_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("GH_TOKEN="):
                        return line.split("=", 1)[1].strip()
        except Exception:
            pass
    return ""


def run_deploy(svc: str):
    """Pull latest main and rebuild/restart the target service container."""
    global deploy_state
    cname = SERVICES[svc]
    repo_dir = os.path.join(WORKSPACE, REPO_DIRS[svc])
    gh_token = read_gh_token()
    env = os.environ.copy()
    if gh_token:
        env["GH_TOKEN"] = gh_token

    try:
        deploy_state = {"running": True, "service": svc, "status": f"pulling {svc}...", "output": ""}
        subprocess.run(["git", "config", "--global", "--add", "safe.directory", "*"], check=False, capture_output=True)
        if gh_token:
            subprocess.run(
                [
                    "git",
                    "config",
                    "--global",
                    f"url.https://x-access-token:{gh_token}@github.com/.insteadOf",
                    "https://github.com/",
                ],
                check=False,
                capture_output=True,
            )
        p1 = subprocess.run(
            ["git", "-C", repo_dir, "fetch", "origin", "main"],
            capture_output=True,
            text=True,
            env=env,
        )
        p2 = subprocess.run(
            ["git", "-C", repo_dir, "reset", "--hard", "origin/main"],
            capture_output=True,
            text=True,
            env=env,
        )
        if p1.returncode != 0 or p2.returncode != 0:
            deploy_state = {
                "running": False,
                "service": svc,
                "status": f"git pull failed ({svc})",
                "output": (p1.stderr + "\n" + p2.stderr).strip()[-1000:],
            }
            return

        deploy_state = {"running": True, "service": svc, "status": f"building {svc}...", "output": p2.stdout.strip()}
        project_name = os.environ.get("COMPOSE_PROJECT_NAME", os.path.basename(os.path.abspath(WORKSPACE)))
        p3 = subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                project_name,
                "-f",
                os.path.join(WORKSPACE, "docker-compose.yml"),
                "up",
                "-d",
                "--build",
                cname,
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        if p3.returncode != 0:
            deploy_state = {
                "running": False,
                "service": svc,
                "status": f"build failed ({svc})",
                "output": (p3.stdout + "\n" + p3.stderr).strip()[-1500:],
            }
            return

        deploy_state = {
            "running": False,
            "service": svc,
            "status": f"deployed {svc}",
            "output": p2.stdout.strip(),
        }
    except Exception as e:
        deploy_state = {"running": False, "service": svc, "status": f"error: {e}", "output": str(e)}
    finally:
        deploy_lock.release()


def list_service_files(svc: str) -> list[str]:
    """List non-ignored files inside a service's repository directory."""
    root = os.path.realpath(os.path.join(WORKSPACE, REPO_DIRS[svc]))
    result = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info"))
        for fname in sorted(filenames):
            full = os.path.join(dirpath, fname)
            rel = os.path.relpath(full, root).replace("\\", "/")
            result.append(rel)
    return result


def read_service_file(svc: str, rel_path: str) -> tuple[bool, str]:
    """Safely read a file within a service's repository directory."""
    root = os.path.realpath(os.path.join(WORKSPACE, REPO_DIRS[svc]))
    target = os.path.realpath(os.path.join(root, rel_path))
    if not (target == root or target.startswith(root + os.sep)):
        return False, "invalid path"
    if not os.path.isfile(target):
        return False, "file not found"
    try:
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(200_000)
        return True, content
    except Exception as e:
        return False, str(e)


class UnixHTTPConnection(http.client.HTTPConnection):
    """HTTP client over Docker's Unix domain socket."""

    def __init__(self, socket_path="/var/run/docker.sock"):
        super().__init__("localhost")
        self.socket_path = socket_path

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(5)
        sock.connect(self.socket_path)
        self.sock = sock


def docker_get(path: str) -> bytes:
    conn = UnixHTTPConnection()
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.read()
    finally:
        conn.close()


def demux_docker_logs(raw: bytes) -> list[str]:
    """Strip Docker's 8-byte multiplexed stream headers when present."""
    lines = []
    i = 0
    n = len(raw)
    if n >= 8 and raw[0] in (1, 2) and raw[1:4] == b"\x00\x00\x00":
        chunks = []
        while i + 8 <= n:
            size = int.from_bytes(raw[i + 4 : i + 8], "big")
            i += 8
            chunks.append(raw[i : i + size])
            i += size
        text = b"".join(chunks).decode("utf-8", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")
    for line in text.splitlines():
        if line.strip():
            lines.append(line)
    return lines


def parse_iso_ts(ts: str) -> float:
    try:
        s = ts.rstrip("Z")
        if "." in s:
            head, frac = s.split(".", 1)
            s = f"{head}.{frac[:6]}"
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def match_service_by_uri(uri: str) -> str | None:
    for svc_id, prefix in PATH_PREFIXES:
        if prefix and (uri == prefix or uri.startswith(prefix + "/")):
            return svc_id
    return None


def get_caddy_timings(tail: int = 500) -> list[dict]:
    """Parse Caddy JSON access logs to extract per-request durations in ms."""
    if not CADDY_CONTAINER:
        return []
    timings = []
    try:
        raw = docker_get(f"/containers/{CADDY_CONTAINER}/logs?stdout=1&stderr=1&tail={tail}")
        for line in demux_docker_logs(raw):
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            req = obj.get("request")
            if not req or "duration" not in obj:
                continue
            svc_id = match_service_by_uri(req.get("uri", ""))
            if not svc_id:
                continue
            timings.append(
                {
                    "ts": float(obj.get("ts", 0)),
                    "service": svc_id,
                    "method": req.get("method", ""),
                    "status": int(obj.get("status", 0)),
                    "ms": round(float(obj["duration"]) * 1000, 1),
                    "used": False,
                }
            )
    except Exception:
        pass
    return timings


def get_dynamic_mc_services() -> list[dict]:
    """Discover Docker containers labeled lets.minecraft=true so new MC servers appear in Docklogs."""
    try:
        flt = quote(json.dumps({"label": ["lets.minecraft=true"]}))
        data = json.loads(docker_get(f"/containers/json?all=1&filters={flt}").decode("utf-8", errors="replace"))
    except Exception:
        return []
    found = []
    for c in data:
        names = c.get("Names") or []
        if not names:
            continue
        cname = names[0].lstrip("/")
        found.append({"id": cname, "container": cname, "perm_id": "minecraft"})
    found.sort(key=lambda x: x["id"])
    return found


def get_effective_service_list() -> list[dict]:
    seen = {s["id"] for s in SERVICE_LIST}
    out = list(SERVICE_LIST)
    for mc in get_dynamic_mc_services():
        if mc["id"] not in seen:
            out.append(mc)
            seen.add(mc["id"])
    return out


def get_status(service_list: list[dict] | None = None) -> dict:
    svc_list = service_list if service_list is not None else get_effective_service_list()
    svc_map = {s["id"]: s["container"] for s in svc_list}
    try:
        data = json.loads(docker_get("/containers/json?all=1").decode("utf-8", errors="replace"))
    except Exception:
        return {k: {"state": "unknown", "status": "error"} for k in svc_map}

    by_name = {}
    for c in data:
        for name in c.get("Names", []):
            by_name[name.lstrip("/")] = {
                "state": c.get("State", "unknown"),
                "status": c.get("Status", ""),
            }
    return {k: by_name.get(v, {"state": "missing", "status": "not found"}) for k, v in svc_map.items()}


def get_logs(service: str, tail: int = 200) -> list[dict]:
    svc_list = get_effective_service_list()
    if service == "all":
        service_ids = [s["id"] for s in svc_list if not s.get("filter")]
    else:
        service_ids = [service]
    return get_logs_multi(service_ids, tail, svc_list)


def get_logs_multi(service_ids: list[str], tail: int = 200, service_list: list[dict] | None = None) -> list[dict]:
    svc_list = service_list if service_list is not None else get_effective_service_list()
    svc_map = {s["id"]: s["container"] for s in svc_list}
    targets = [(sid, svc_map[sid]) for sid in service_ids if sid in svc_map]
    if not targets:
        return []
    timings = get_caddy_timings(tail=max(300, tail * 2))
    entries = []
    for key, cname in targets:
        flt = SERVICE_FILTERS.get(key)
        fetch_tail = max(tail * 4, 500) if flt else tail
        try:
            raw = docker_get(f"/containers/{cname}/logs?stdout=1&stderr=1&tail={fetch_tail}&timestamps=1")
            for line in demux_docker_logs(raw):
                ts, _, msg = line.partition(" ")
                if flt and not flt.search(msg):
                    continue
                m = REQ_RE.search(msg)
                ms = None
                if m:
                    method, _, status_s = m.group(1), m.group(2), m.group(3)
                    status_i = int(status_s)
                    epoch = parse_iso_ts(ts)
                    best = None
                    best_diff = 3.0
                    for t in timings:
                        if t["used"] or t["service"] != key or t["method"] != method or t["status"] != status_i:
                            continue
                        diff = abs(t["ts"] - epoch)
                        if diff < best_diff:
                            best_diff = diff
                            best = t
                    if best is not None:
                        best["used"] = True
                        ms = best["ms"]
                status = int(m.group(3)) if m else (500 if ("ERROR:" in msg or "Traceback" in msg or "failure" in msg.lower()) else None)
                entries.append(
                    {
                        "ts": ts,
                        "service": key,
                        "msg": msg,
                        "is_req": bool(m),
                        "status": status,
                        "ms": ms,
                    }
                )
        except Exception as e:
            entries.append({"ts": "", "service": key, "msg": f"error reading logs: {e}", "is_req": False, "status": None, "ms": None})
    entries.sort(key=lambda x: x["ts"])
    return entries[-tail:]


def _allowed_services(headers) -> tuple[list[dict], bool]:
    svc_list = get_effective_service_list()
    role = (headers.get("X-Auth-Role") or "").strip().lower()
    raw_perms = headers.get("X-Auth-Permissions") or ""
    if not role and not raw_perms:
        return svc_list, True
    perms = {p.strip() for p in raw_perms.split(",") if p.strip()}
    if role == "admin" or "logs" in perms:
        return svc_list, role == "admin"
    allowed = [
        s
        for s in svc_list
        if f"logs:{s['id']}" in perms or (s.get("perm_id") and f"logs:{s['perm_id']}" in perms)
    ]
    return allowed, False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def send_json(self, code: int, obj: dict):
        payload = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def send_static_file(self, rel_path: str, immutable: bool = False):
        target = (STATIC_DIR / rel_path).resolve()
        static_root = STATIC_DIR.resolve()
        if not str(target).startswith(str(static_root)) or not target.is_file():
            self.send_response(404)
            self.end_headers()
            return
        mime, _ = mimetypes.guess_type(target.name)
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Cache-Control",
            "public, max-age=31536000, immutable" if immutable else "no-cache",
        )
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path.endswith("/api/deploy"):
            _, is_admin = _allowed_services(self.headers)
            if not is_admin:
                self.send_json(403, {"error": "admin required to deploy"})
                return
            qs = parse_qs(parsed.query)
            svc = qs.get("service", [""])[0]
            if svc not in SERVICES or svc not in REPO_DIRS:
                self.send_json(400, {"error": "invalid service"})
                return
            if not deploy_lock.acquire(blocking=False):
                self.send_json(409, deploy_state)
                return
            threading.Thread(target=run_deploy, args=(svc,), daemon=True).start()
            self.send_json(202, {"started": svc})
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        allowed_list, is_admin = _allowed_services(self.headers)
        allowed_ids = {s["id"] for s in allowed_list}

        if parsed.path.endswith("/api/config"):
            repo_keys = [s["id"] for s in allowed_list if s["id"] in REPO_DIRS] if is_admin else []
            self.send_json(
                200,
                {
                    "title": TITLE,
                    "services": [s["id"] for s in allowed_list],
                    "repo_services": repo_keys,
                    "is_admin": is_admin,
                },
            )
            return

        if parsed.path.endswith("/api/files"):
            if not is_admin:
                self.send_json(403, {"error": "admin required"})
                return
            svc = qs.get("service", [""])[0]
            if svc not in REPO_DIRS:
                self.send_json(400, {"error": "invalid service"})
                return
            self.send_json(200, {"files": list_service_files(svc)})
            return

        if parsed.path.endswith("/api/file"):
            if not is_admin:
                self.send_json(403, {"error": "admin required"})
                return
            svc = qs.get("service", [""])[0]
            path = qs.get("path", [""])[0]
            if svc not in REPO_DIRS or not path:
                self.send_json(400, {"error": "invalid request"})
                return
            ok, content = read_service_file(svc, path)
            if not ok:
                self.send_json(404, {"error": content})
                return
            self.send_json(200, {"path": path, "content": content})
            return

        if parsed.path.endswith("/api/logs"):
            raw_svcs = qs.get("services", [""])[0].strip()
            svc = qs.get("service", ["all"])[0].strip()
            try:
                tail = max(10, min(1000, int(qs.get("tail", ["250"])[0])))
            except ValueError:
                tail = 250

            if raw_svcs and raw_svcs != "all":
                req_ids = [s.strip() for s in raw_svcs.split(",") if s.strip()]
                forbidden = [s for s in req_ids if s not in allowed_ids]
                if forbidden:
                    self.send_json(403, {"error": f"not permitted for {','.join(forbidden)}"})
                    return
                logs = get_logs_multi(req_ids, tail, allowed_list)
            elif svc != "all":
                if svc not in allowed_ids:
                    self.send_json(403, {"error": f"not permitted for {svc}"})
                    return
                logs = get_logs_multi([svc], tail, allowed_list)
            else:
                all_ids = [s["id"] for s in allowed_list if not s.get("filter")]
                logs = get_logs_multi(all_ids, tail, allowed_list)
            status = {k: v for k, v in get_status(allowed_list).items() if k in allowed_ids}
            self.send_json(200, {"status": status, "logs": logs, "deploy": deploy_state if is_admin else {}})
            return

        if "/assets/" in parsed.path:
            asset_rel = "assets/" + parsed.path.split("/assets/", 1)[1]
            self.send_static_file(asset_rel, immutable=True)
            return

        if parsed.path != "/" and not parsed.path.endswith("/"):
            self.send_response(302)
            self.send_header("Location", parsed.path + "/")
            self.end_headers()
            return

        self.send_static_file("index.html", immutable=False)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
