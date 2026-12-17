import http.client
import json
import os
import re
import socket
import subprocess
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

WORKSPACE = os.environ.get("WORKSPACE", "/workspace")
CADDY_CONTAINER = os.environ.get("CADDY_CONTAINER", "").strip()
TITLE = os.environ.get("TITLE", "logs")
PORT = int(os.environ.get("PORT", "8000"))
GH_TOKEN_FILE = os.environ.get("GH_TOKEN_FILE", "").strip()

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


def get_status() -> dict:
    try:
        data = json.loads(docker_get("/containers/json?all=1").decode("utf-8", errors="replace"))
    except Exception:
        return {k: {"state": "unknown", "status": "error"} for k in SERVICES}

    by_name = {}
    for c in data:
        for name in c.get("Names", []):
            by_name[name.lstrip("/")] = {
                "state": c.get("State", "unknown"),
                "status": c.get("Status", ""),
            }
    return {k: by_name.get(v, {"state": "missing", "status": "not found"}) for k, v in SERVICES.items()}


def get_logs(service: str, tail: int = 200) -> list[dict]:
    if service == "all":
        service_ids = [s["id"] for s in SERVICE_LIST if not s.get("filter")]
    else:
        service_ids = [service]
    return get_logs_multi(service_ids, tail)


def get_logs_multi(service_ids: list[str], tail: int = 200) -> list[dict]:
    targets = [(sid, SERVICES[sid]) for sid in service_ids if sid in SERVICES]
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


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #090b0f;
    --panel: #10141b;
    --panel-2: #161b24;
    --border: #222936;
    --border-hi: #344054;
    --text: #e2e8f0;
    --muted: #8b95a7;
    --dim: #5c6678;
    --accent: #38bdf8;
    --green: #4ade80;
    --yellow: #facc15;
    --red: #f87171;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: var(--bg); color: var(--text); font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; min-height: 100vh; }
  header { position: sticky; top: 0; z-index: 20; background: rgba(9, 11, 15, 0.94); backdrop-filter: blur(8px); border-bottom: 1px solid var(--border); padding: 10px 14px; display: flex; flex-direction: column; gap: 8px; }
  .bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .brand { font-weight: 700; color: #fff; letter-spacing: 0.3px; margin-right: 4px; display: flex; align-items: center; gap: 6px; }
  .brand-badge { font-size: 10px; padding: 1px 6px; border-radius: 999px; background: #1e293b; color: var(--accent); border: 1px solid #2b3b52; }
  .tabs { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
  button, select, a.nav { background: var(--panel); color: var(--muted); border: 1px solid var(--border); border-radius: 6px; padding: 4px 10px; font: inherit; cursor: pointer; transition: all .12s ease; text-decoration: none; display: inline-flex; align-items: center; gap: 5px; }
  button:hover, a.nav:hover, select:hover { color: #fff; border-color: var(--border-hi); background: var(--panel-2); }
  button:disabled { opacity: 0.4; cursor: not-allowed; }
  button.active { background: #e2e8f0; color: #090b0f; border-color: #e2e8f0; font-weight: 600; }
  button.multi-on { background: #0f2942; color: var(--accent); border-color: #2563eb; }
  button.deploy { color: #7dd3fc; border-color: #1e3a5f; background: #0c192c; }
  button.deploy:hover:not(:disabled) { background: #122845; border-color: #38bdf8; color: #fff; }
  .dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: #475569; flex-shrink: 0; }
  .dot.running { background: #22c55e; box-shadow: 0 0 6px #22c55e88; }
  .dot.exited, .dot.restarting, .dot.missing { background: #ef4444; box-shadow: 0 0 6px #ef444488; }
  .lvl-pills { display: flex; gap: 4px; }
  .lvl-pills button { padding: 3px 8px; font-size: 11.5px; }
  .lvl-pills button.active.err { background: #451a1a; color: #fecaca; border-color: #ef4444; }
  .lvl-pills button.active.warn { background: #422006; color: #fde68a; border-color: #eab308; }
  .lvl-pills button.active.ok { background: #052e16; color: #bbf7d0; border-color: #22c55e; }
  input[type=text] { background: var(--panel); color: #fff; border: 1px solid var(--border); border-radius: 6px; padding: 4px 10px; font: inherit; width: 200px; }
  input[type=text]:focus, select:focus { outline: none; border-color: var(--accent); }
  label.chk { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); cursor: pointer; user-select: none; font-size: 12px; padding: 2px 4px; }
  label.chk:hover { color: #fff; }
  .spacer { flex: 1; }
  #deployStatus { color: var(--accent); font-size: 12px; }
  #meta { color: var(--muted); font-size: 12px; }
  main { padding: 8px 14px 48px; user-select: text; -webkit-user-select: text; }
  .row { display: flex; gap: 10px; padding: 3px 6px; border-radius: 4px; border-bottom: 1px solid #131720; white-space: pre-wrap; word-break: break-word; cursor: pointer; align-items: baseline; }
  .row:hover { background: #121722; }
  .row.nowrap { white-space: pre; overflow-x: auto; word-break: normal; }
  .ts { color: var(--dim); flex-shrink: 0; font-size: 11.5px; }
  .svc { min-width: 68px; flex-shrink: 0; text-transform: uppercase; font-weight: 600; font-size: 11.5px; }
  .ms { width: 58px; flex-shrink: 0; text-align: right; color: var(--dim); font-size: 11.5px; }
  .ms.fast { color: var(--green); }
  .ms.med { color: var(--yellow); }
  .ms.slow { color: var(--red); font-weight: 600; }
  .msg { color: var(--text); flex: 1; min-width: 0; }
  .s2 { color: var(--green); }
  .s4 { color: var(--yellow); }
  .s5 { color: var(--red); }
  .empty { padding: 36px; text-align: center; color: var(--dim); }
  #filesPanel { display: none; border-bottom: 1px solid var(--border); background: #0c0f15; height: 58vh; }
  #filesPanel.open { display: flex; }
  #fileList { width: 280px; border-right: 1px solid var(--border); overflow-y: auto; padding: 8px; flex-shrink: 0; }
  #fileFilter { width: 100%; margin-bottom: 8px; }
  .fitem { padding: 4px 8px; border-radius: 4px; cursor: pointer; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .fitem:hover { background: var(--panel-2); color: #fff; }
  .fitem.active { background: #1e293b; color: #fff; }
  #fileViewWrap { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  #fileBar { padding: 6px 12px; border-bottom: 1px solid var(--border); color: var(--muted); font-size: 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  #fileBarActions { display: flex; gap: 6px; }
  #fileContent { flex: 1; overflow: auto; padding: 12px; color: var(--text); white-space: pre; tab-size: 4; }
  #jumpBottom { position: fixed; bottom: 18px; right: 18px; z-index: 30; display: none; background: #1e293b; color: #fff; border: 1px solid #38bdf8; border-radius: 999px; padding: 6px 14px; box-shadow: 0 6px 20px #00000088; }
  #jumpBottom.show { display: inline-flex; }
  #toast { position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%); background: #1e293b; color: #fff; border: 1px solid var(--border-hi); border-radius: 6px; padding: 6px 14px; font-size: 12px; display: none; z-index: 40; }
  #toast.show { display: block; }
  @media (max-width: 720px) {
    #filesPanel.open { flex-direction: column; height: 75vh; }
    #fileList { width: 100%; height: 180px; border-right: none; border-bottom: 1px solid var(--border); }
    input[type=text] { width: 140px; }
  }
</style>
</head>
<body>
<header>
  <div class="bar">
    <span class="brand">__TITLE__ <span class="brand-badge" id="modeBadge">ALL</span></span>
    <div class="tabs" id="tabs">
      <button data-svc="all" class="active">all</button>
      __TABS__
    </div>
    <button id="multiBtn" title="Toggle multi-service selection (or Ctrl+click any service)">multi</button>
    <div class="spacer"></div>
    <a class="nav" href="/portal">portal</a>
    <a class="nav" href="/admin/db/">db</a>
    <a class="nav" href="/admin">admin</a>
  </div>
  <div class="bar">
    <input id="q" type="text" placeholder="filter logs... (/ to focus)">
    <div class="lvl-pills" id="lvlPills">
      <button data-lvl="all" class="active">all</button>
      <button data-lvl="err" class="err">errors</button>
      <button data-lvl="warn" class="warn">4xx</button>
      <button data-lvl="ok" class="ok">2xx</button>
      <button data-lvl="slow" class="err">slow &gt;500ms</button>
    </div>
    <select id="tailSel" title="Lines to fetch">
      <option value="100">100 lines</option>
      <option value="250" selected>250 lines</option>
      <option value="500">500 lines</option>
      <option value="1000">1000 lines</option>
    </select>
    <label class="chk"><input id="reqOnly" type="checkbox"> requests</label>
    <label class="chk"><input id="timing" type="checkbox" checked> speed</label>
    <label class="chk"><input id="wrapChk" type="checkbox" checked> wrap</label>
    <label class="chk"><input id="live" type="checkbox" checked> live</label>
    <button id="refresh">refresh</button>
    <button id="copyLogs">copy</button>
    <button id="dlLogs">save .log</button>
    <button id="filesBtn" style="display:none">files</button>
    <button id="deployBtn" class="deploy" style="display:none">pull &amp; deploy</button>
    <span id="deployStatus"></span>
    <div class="spacer"></div>
    <span id="meta"></span>
  </div>
</header>
<section id="filesPanel">
  <div id="fileList">
    <input id="fileFilter" type="text" placeholder="find file...">
    <div id="fileItems"></div>
  </div>
  <div id="fileViewWrap">
    <div id="fileBar"><span id="filePath">select a file</span><div id="fileBarActions"><button id="copyFile">copy</button><button id="closeFiles">close</button></div></div>
    <pre id="fileContent"></pre>
  </div>
</section>
<main id="logs"></main>
<button id="jumpBottom">↓ bottom</button>
<div id="toast"></div>
<script>
  const base = location.pathname.replace(/\/$/, '');
  const PALETTE = ['#60a5fa', '#c084fc', '#34d399', '#f472b6', '#fbbf24', '#38bdf8', '#fb7185', '#a3e635'];
  const ALL_SVCS = __SVC_IDS__;
  const REPO_SVCS = new Set(__REPO_SVCS__);
  const svcColor = {};
  ALL_SVCS.forEach((id, idx) => { svcColor[id] = PALETTE[idx % PALETTE.length]; });

  const urlParams = new URLSearchParams(location.search);
  const initSvcs = urlParams.get('services') || urlParams.get('service') || localStorage.getItem('logs_svcs') || 'all';

  let selectedSvcs = initSvcs === 'all'
    ? new Set(['all'])
    : new Set(initSvcs.split(',').map(s => s.trim()).filter(s => ALL_SVCS.includes(s)));
  if (!selectedSvcs.size) selectedSvcs = new Set(['all']);

  let multiMode = selectedSvcs.size > 1 && !selectedSvcs.has('all');
  let lvlFilter = 'all';
  let timer = null;
  let filesOpen = false;
  let cachedFiles = [];
  let activeFile = '';
  let lastRows = [];
  let toastTimer = null;

  const esc = s => s.replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
  const fmtTs = ts => {
    if (!ts) return '';
    const d = new Date(ts);
    return isNaN(d) ? ts.slice(11, 19) : d.toLocaleTimeString('en-GB', { hour12: false });
  };
  const fmtMs = ms => ms == null ? '' : (ms >= 1000 ? (ms / 1000).toFixed(2) + 's' : Math.round(ms) + 'ms');

  function showToast(msg) {
    const t = document.getElementById('toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('show'), 1400);
  }

  async function copyText(text, btn) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    if (btn) {
      const prev = btn.textContent;
      btn.textContent = 'copied';
      setTimeout(() => { btn.textContent = prev; }, 1100);
    }
    showToast('copied to clipboard');
  }

  function singleSvc() {
    if (selectedSvcs.has('all') || selectedSvcs.size !== 1) return null;
    return [...selectedSvcs][0];
  }

  function syncSelectionUI() {
    const isAll = selectedSvcs.has('all');
    document.querySelectorAll('#tabs button[data-svc]').forEach(b => {
      const id = b.dataset.svc;
      b.classList.toggle('active', isAll ? id === 'all' : selectedSvcs.has(id));
    });
    document.getElementById('multiBtn').classList.toggle('multi-on', multiMode);
    const label = isAll ? 'ALL' : [...selectedSvcs].map(s => s.toUpperCase()).join(' + ');
    document.getElementById('modeBadge').textContent = label;
    localStorage.setItem('logs_svcs', isAll ? 'all' : [...selectedSvcs].join(','));
    const nextUrl = isAll ? location.pathname : `${location.pathname}?services=${encodeURIComponent([...selectedSvcs].join(','))}`;
    history.replaceState(null, '', nextUrl);
  }

  function updateSvcButtons(d) {
    const deployBtn = document.getElementById('deployBtn');
    const filesBtn = document.getElementById('filesBtn');
    const st = document.getElementById('deployStatus');
    const one = singleSvc();
    if (!one || !REPO_SVCS.has(one)) {
      deployBtn.style.display = 'none';
      filesBtn.style.display = 'none';
      if (filesOpen) toggleFiles(false);
    } else {
      deployBtn.style.display = '';
      filesBtn.style.display = '';
      deployBtn.textContent = `pull & deploy ${one}`;
      deployBtn.disabled = !!(d && d.running);
      filesBtn.classList.toggle('active', filesOpen);
    }
    if (d && d.status && d.status !== 'idle') {
      st.textContent = d.status;
      st.title = d.output || '';
    } else {
      st.textContent = '';
    }
  }

  async function loadFiles() {
    const one = singleSvc();
    if (!one) return;
    const r = await fetch(`${base}/api/files?service=${one}`);
    const data = await r.json();
    cachedFiles = data.files || [];
    renderFileList();
  }

  function renderFileList() {
    const q = document.getElementById('fileFilter').value.trim().toLowerCase();
    const list = q ? cachedFiles.filter(f => f.toLowerCase().includes(q)) : cachedFiles;
    document.getElementById('fileItems').innerHTML = list
      .map(f => `<div class="fitem ${f === activeFile ? 'active' : ''}" data-path="${esc(f)}">${esc(f)}</div>`)
      .join('');
  }

  async function openFile(path) {
    const one = singleSvc();
    if (!one) return;
    activeFile = path;
    renderFileList();
    document.getElementById('filePath').textContent = `${one}/${path}`;
    document.getElementById('fileContent').textContent = 'loading...';
    const r = await fetch(`${base}/api/file?service=${one}&path=${encodeURIComponent(path)}`);
    const data = await r.json();
    document.getElementById('fileContent').textContent = data.content ?? data.error ?? '';
  }

  function toggleFiles(force) {
    filesOpen = typeof force === 'boolean' ? force : !filesOpen;
    document.getElementById('filesPanel').classList.toggle('open', filesOpen);
    document.getElementById('filesBtn').classList.toggle('active', filesOpen);
    if (filesOpen) loadFiles();
  }

  async function load() {
    try {
      const tail = document.getElementById('tailSel').value;
      const svcsParam = selectedSvcs.has('all') ? 'all' : [...selectedSvcs].join(',');
      const r = await fetch(`${base}/api/logs?services=${encodeURIComponent(svcsParam)}&tail=${tail}`);
      const data = await r.json();
      for (const [k, v] of Object.entries(data.status || {})) {
        const el = document.getElementById('dot-' + k);
        if (el) { el.className = 'dot ' + (v.state || ''); el.title = v.status || v.state; }
      }
      updateSvcButtons(data.deploy);
      const q = document.getElementById('q').value.trim().toLowerCase();
      const reqOnly = document.getElementById('reqOnly').checked;
      const showTiming = document.getElementById('timing').checked;
      const wrap = document.getElementById('wrapChk').checked;
      const rows = (data.logs || []).filter(e => {
        if (reqOnly && !e.is_req) return false;
        if (lvlFilter === 'err' && !(e.status >= 500 || /error|exception|traceback/i.test(e.msg))) return false;
        if (lvlFilter === 'warn' && !(e.status >= 400 && e.status < 500)) return false;
        if (lvlFilter === 'ok' && !(e.status >= 200 && e.status < 300)) return false;
        if (lvlFilter === 'slow' && !(e.ms != null && e.ms >= 500)) return false;
        if (q && !(e.msg.toLowerCase().includes(q) || e.service.includes(q))) return false;
        return true;
      });
      const timed = rows.map(e => e.ms).filter(v => v != null);
      const avg = timed.length ? Math.round(timed.reduce((a, b) => a + b, 0) / timed.length) : null;
      const errCount = rows.filter(e => e.status >= 500).length;

      const out = document.getElementById('logs');
      lastRows = rows;
      const sel = window.getSelection();
      const hasSelection = sel && sel.toString().length > 0 && out.contains(sel.anchorNode);
      if (!hasSelection) {
        const atBottom = (window.innerHeight + window.scrollY) >= document.body.offsetHeight - 50;
        const html = rows.length
          ? rows.map((e, i) => {
              let cls = 'msg';
              if (e.status >= 500) cls += ' s5';
              else if (e.status >= 400) cls += ' s4';
              else if (e.status >= 200) cls += ' s2';
              let msHtml = '';
              if (showTiming) {
                let mcls = 'ms';
                if (e.ms != null) mcls += e.ms >= 1000 ? ' slow' : (e.ms >= 200 ? ' med' : ' fast');
                msHtml = `<span class="${mcls}">${fmtMs(e.ms)}</span>`;
              }
              const color = svcColor[e.service] || '#888';
              return `<div class="row ${wrap ? '' : 'nowrap'}" data-idx="${i}"><span class="ts">${fmtTs(e.ts)}</span><span class="svc" style="color:${color}">${esc(e.service)}</span>${msHtml}<span class="${cls}">${esc(e.msg)}</span></div>`;
            }).join('')
          : '<div class="empty">No matching log lines for current selection/filter.</div>';
        if (out.innerHTML !== html) {
          out.innerHTML = html;
          if (atBottom) window.scrollTo(0, document.body.scrollHeight);
        }
      }
      const parts = [`${rows.length} lines`];
      if (errCount) parts.push(`${errCount} errors`);
      if (showTiming && avg != null) parts.push(`avg ${avg}ms`);
      document.getElementById('meta').textContent = parts.join(' · ');
    } catch (e) {
      document.getElementById('meta').textContent = 'offline';
    }
  }

  document.getElementById('deployBtn').onclick = async () => {
    const one = singleSvc();
    if (!one) return;
    document.getElementById('deployBtn').disabled = true;
    document.getElementById('deployStatus').textContent = `starting ${one}...`;
    await fetch(`${base}/api/deploy?service=${one}`, { method: 'POST' });
    load();
  };

  const formatRowsText = () => lastRows.map(e => `${fmtTs(e.ts)} ${e.service.toUpperCase()} ${e.ms != null ? fmtMs(e.ms) + ' ' : ''}${e.msg}`).join('\n');

  document.getElementById('copyLogs').onclick = () => copyText(formatRowsText(), document.getElementById('copyLogs'));
  document.getElementById('dlLogs').onclick = () => {
    const text = formatRowsText();
    if (!text) return;
    const blob = new Blob([text], { type: 'text/plain' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${selectedSvcs.has('all') ? 'all' : [...selectedSvcs].join('-')}-logs.log`;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  document.getElementById('copyFile').onclick = () => copyText(document.getElementById('fileContent').textContent, document.getElementById('copyFile'));

  document.getElementById('logs').onclick = e => {
    if (window.getSelection()?.toString()) return;
    const row = e.target.closest('.row[data-idx]');
    if (!row) return;
    const item = lastRows[Number(row.dataset.idx)];
    if (item) copyText(`${fmtTs(item.ts)} ${item.service.toUpperCase()} ${item.msg}`);
  };

  document.getElementById('filesBtn').onclick = () => toggleFiles();
  document.getElementById('closeFiles').onclick = () => toggleFiles(false);
  document.getElementById('fileFilter').oninput = renderFileList;
  document.getElementById('fileItems').onclick = e => {
    const item = e.target.closest('.fitem[data-path]');
    if (item) openFile(item.dataset.path);
  };

  document.getElementById('multiBtn').onclick = () => {
    multiMode = !multiMode;
    if (!multiMode && selectedSvcs.size > 1) {
      selectedSvcs = new Set([[...selectedSvcs][0]]);
    }
    syncSelectionUI();
    load();
  };

  document.getElementById('tabs').onclick = e => {
    const btn = e.target.closest('button[data-svc]');
    if (!btn) return;
    const id = btn.dataset.svc;
    if (id === 'all') {
      selectedSvcs = new Set(['all']);
      multiMode = false;
    } else if (multiMode || e.ctrlKey || e.metaKey) {
      multiMode = true;
      selectedSvcs.delete('all');
      if (selectedSvcs.has(id)) {
        selectedSvcs.delete(id);
        if (!selectedSvcs.size) { selectedSvcs.add('all'); multiMode = false; }
      } else {
        selectedSvcs.add(id);
      }
    } else {
      selectedSvcs = new Set([id]);
    }
    activeFile = '';
    document.getElementById('filePath').textContent = 'select a file';
    document.getElementById('fileContent').textContent = '';
    syncSelectionUI();
    if (filesOpen && singleSvc()) loadFiles();
    load();
  };

  document.getElementById('lvlPills').onclick = e => {
    const btn = e.target.closest('button[data-lvl]');
    if (!btn) return;
    lvlFilter = btn.dataset.lvl;
    document.querySelectorAll('#lvlPills button').forEach(b => b.classList.toggle('active', b === btn));
    load();
  };

  document.getElementById('q').oninput = load;
  document.getElementById('tailSel').onchange = load;
  document.getElementById('reqOnly').onchange = load;
  document.getElementById('timing').onchange = load;
  document.getElementById('wrapChk').onchange = load;
  document.getElementById('refresh').onclick = load;
  document.getElementById('live').onchange = e => {
    if (e.target.checked) timer = setInterval(load, 3000);
    else clearInterval(timer);
  };

  const jumpBtn = document.getElementById('jumpBottom');
  window.addEventListener('scroll', () => {
    const farUp = (document.body.offsetHeight - (window.innerHeight + window.scrollY)) > 200;
    jumpBtn.classList.toggle('show', farUp);
  });
  jumpBtn.onclick = () => window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });

  document.addEventListener('keydown', e => {
    if (e.key === '/' && document.activeElement.tagName !== 'INPUT') {
      e.preventDefault();
      document.getElementById('q').focus();
    } else if (e.key === 'Escape' && document.activeElement === document.getElementById('q')) {
      document.getElementById('q').value = '';
      document.getElementById('q').blur();
      load();
    }
  });

  syncSelectionUI();
  load();
  timer = setInterval(load, 3000);
</script>
</body>
</html>
"""


def _allowed_services(headers) -> tuple[list[dict], bool]:
    role = (headers.get("X-Auth-Role") or "").strip().lower()
    raw_perms = headers.get("X-Auth-Permissions") or ""
    if not role and not raw_perms:
        return SERVICE_LIST, True
    perms = {p.strip() for p in raw_perms.split(",") if p.strip()}
    if role == "admin" or "logs" in perms:
        return SERVICE_LIST, role == "admin"
    allowed = [s for s in SERVICE_LIST if f"logs:{s['id']}" in perms]
    return allowed, False


def render_html(svc_list: list[dict] | None = None, is_admin: bool = True) -> bytes:
    svc_list = SERVICE_LIST if svc_list is None else svc_list
    tabs = "\n    ".join(
        f'<button data-svc="{s["id"]}"><span class="dot" id="dot-{s["id"]}"></span>{s["id"]}</button>'
        for s in svc_list
    )
    repo_keys = [s["id"] for s in svc_list if s["id"] in REPO_DIRS] if is_admin else []
    html = (
        HTML_TEMPLATE.replace("__TITLE__", TITLE)
        .replace("__TABS__", tabs)
        .replace("__SVC_IDS__", json.dumps([s["id"] for s in svc_list]))
        .replace("__REPO_SVCS__", json.dumps(repo_keys))
    )
    return html.encode("utf-8")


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
                logs = get_logs_multi(req_ids, tail)
            elif svc != "all":
                if svc not in allowed_ids:
                    self.send_json(403, {"error": f"not permitted for {svc}"})
                    return
                logs = get_logs_multi([svc], tail)
            else:
                all_ids = [s["id"] for s in allowed_list if not s.get("filter")]
                logs = get_logs_multi(all_ids, tail)
            status = {k: v for k, v in get_status().items() if k in allowed_ids}
            self.send_json(200, {"status": status, "logs": logs, "deploy": deploy_state if is_admin else {}})
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(render_html(allowed_list, is_admin))


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
