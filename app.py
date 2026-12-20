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
SERVICE_MAP = {s["id"]: s for s in SERVICE_LIST}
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
        svc_cfg = SERVICE_MAP.get(svc, {})
        project_name = svc_cfg.get("compose_project") or os.environ.get(
            "COMPOSE_PROJECT_NAME", os.path.basename(os.path.abspath(WORKSPACE))
        )
        compose_file = svc_cfg.get("compose_file") or os.path.join(WORKSPACE, "docker-compose.yml")
        compose_service = svc_cfg.get("compose_service") or cname
        p3 = subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                project_name,
                "-f",
                compose_file,
                "up",
                "-d",
                "--build",
                compose_service,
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
        targets = [(s["id"], s["container"]) for s in SERVICE_LIST if not s.get("filter")]
    else:
        targets = [(service, SERVICES[service])]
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
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0c0c0c; color: #d4d4d4; font: 13px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  header { position: sticky; top: 0; z-index: 10; background: #0c0c0c; border-bottom: 1px solid #222; padding: 10px 14px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
  .tabs { display: flex; gap: 4px; }
  button { background: #161616; color: #aaa; border: 1px solid #2a2a2a; padding: 4px 10px; font: inherit; cursor: pointer; }
  button:hover { color: #fff; border-color: #444; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  button.active { background: #e5e5e5; color: #0c0c0c; border-color: #e5e5e5; }
  button.deploy { color: #e5e5e5; border-color: #3a3a3a; }
  .dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: 5px; background: #555; }
  .dot.running { background: #22c55e; }
  .dot.exited, .dot.restarting, .dot.missing { background: #ef4444; }
  input[type=text] { background: #141414; color: #e5e5e5; border: 1px solid #2a2a2a; padding: 4px 8px; font: inherit; width: 170px; }
  input[type=text]:focus { outline: none; border-color: #555; }
  label { display: flex; align-items: center; gap: 5px; color: #999; cursor: pointer; user-select: none; }
  .spacer { flex: 1; }
  #deployStatus { color: #999; font-size: 12px; }
  #meta { color: #666; font-size: 12px; }
  main { padding: 8px 14px 24px; user-select: text; -webkit-user-select: text; }
  .row { display: flex; gap: 10px; padding: 2px 0; border-bottom: 1px solid #141414; white-space: pre-wrap; word-break: break-all; user-select: text; -webkit-user-select: text; }
  .ts { color: #555; flex-shrink: 0; }
  .svc { color: #888; min-width: 42px; flex-shrink: 0; text-transform: uppercase; }
  .ms { width: 58px; flex-shrink: 0; text-align: right; color: #555; }
  .ms.fast { color: #4ade80; }
  .ms.med { color: #facc15; }
  .ms.slow { color: #f87171; }
  .msg { color: #d4d4d4; }
  .s2 { color: #4ade80; }
  .s4 { color: #facc15; }
  .s5 { color: #f87171; }
  #filesPanel { display: none; border-bottom: 1px solid #222; background: #101010; height: 60vh; }
  #filesPanel.open { display: flex; }
  #fileList { width: 280px; border-right: 1px solid #222; overflow-y: auto; padding: 8px; flex-shrink: 0; }
  #fileFilter { width: 100%; margin-bottom: 8px; }
  .fitem { padding: 3px 6px; cursor: pointer; color: #aaa; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .fitem:hover { background: #1a1a1a; color: #fff; }
  .fitem.active { background: #222; color: #fff; }
  #fileViewWrap { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  #fileBar { padding: 6px 12px; border-bottom: 1px solid #222; color: #888; font-size: 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  #fileBarActions { display: flex; gap: 6px; }
  #fileContent { flex: 1; overflow: auto; padding: 12px; color: #d4d4d4; white-space: pre; tab-size: 4; user-select: text; -webkit-user-select: text; }
  @media (max-width: 700px) {
    #filesPanel.open { flex-direction: column; height: 75vh; }
    #fileList { width: 100%; height: 180px; border-right: none; border-bottom: 1px solid #222; }
  }
</style>
</head>
<body>
<header>
  <div class="tabs" id="tabs">
    <button data-svc="all" class="active">all</button>
    __TABS__
  </div>
  <input id="q" type="text" placeholder="filter...">
  <label><input id="reqOnly" type="checkbox"> requests</label>
  <label><input id="timing" type="checkbox" checked> speed</label>
  <label><input id="live" type="checkbox" checked> live</label>
  <button id="refresh">refresh</button>
  <button id="copyLogs">copy</button>
  <button id="filesBtn" style="display:none">files</button>
  <button id="deployBtn" class="deploy" style="display:none">pull &amp; deploy</button>
  <span id="deployStatus"></span>
  <div class="spacer"></div>
  <span id="meta"></span>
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
<script>
  const base = location.pathname.replace(/\/$/, '');
  const PALETTE = ['#60a5fa', '#c084fc', '#34d399', '#f472b6', '#fbbf24', '#38bdf8'];
  const REPO_SVCS = new Set(__REPO_SVCS__);
  const svcColor = {};
  __SVC_IDS__.forEach((id, idx) => { svcColor[id] = PALETTE[idx % PALETTE.length]; });

  let svc = 'all';
  let timer = null;
  let filesOpen = false;
  let cachedFiles = [];
  let activeFile = '';
  let lastRows = [];

  const esc = s => s.replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
  const fmtTs = ts => ts ? ts.slice(11, 19) : '';
  const fmtMs = ms => ms == null ? '' : (ms >= 1000 ? (ms / 1000).toFixed(2) + 's' : Math.round(ms) + 'ms');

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
    const prev = btn.textContent;
    btn.textContent = 'copied';
    setTimeout(() => { btn.textContent = prev; }, 1200);
  }

  function updateSvcButtons(d) {
    const deployBtn = document.getElementById('deployBtn');
    const filesBtn = document.getElementById('filesBtn');
    const st = document.getElementById('deployStatus');
    if (svc === 'all' || !REPO_SVCS.has(svc)) {
      deployBtn.style.display = 'none';
      filesBtn.style.display = 'none';
      if (filesOpen) toggleFiles(false);
    } else {
      deployBtn.style.display = '';
      filesBtn.style.display = '';
      deployBtn.textContent = `pull & deploy ${svc}`;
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
    if (svc === 'all') return;
    const r = await fetch(`${base}/api/files?service=${svc}`);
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
    activeFile = path;
    renderFileList();
    document.getElementById('filePath').textContent = `${svc}/${path}`;
    document.getElementById('fileContent').textContent = 'loading...';
    const r = await fetch(`${base}/api/file?service=${svc}&path=${encodeURIComponent(path)}`);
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
      const r = await fetch(`${base}/api/logs?service=${svc}&tail=250`);
      const data = await r.json();
      for (const [k, v] of Object.entries(data.status || {})) {
        const el = document.getElementById('dot-' + k);
        if (el) { el.className = 'dot ' + (v.state || ''); el.title = v.status || v.state; }
      }
      updateSvcButtons(data.deploy);
      const q = document.getElementById('q').value.trim().toLowerCase();
      const reqOnly = document.getElementById('reqOnly').checked;
      const showTiming = document.getElementById('timing').checked;
      const rows = (data.logs || []).filter(e => {
        if (reqOnly && !e.is_req) return false;
        if (q && !(e.msg.toLowerCase().includes(q) || e.service.includes(q))) return false;
        return true;
      });
      const timed = rows.map(e => e.ms).filter(v => v != null);
      const avg = timed.length ? Math.round(timed.reduce((a, b) => a + b, 0) / timed.length) : null;

      const out = document.getElementById('logs');
      lastRows = rows;
      const sel = window.getSelection();
      const hasSelection = sel && sel.toString().length > 0 && out.contains(sel.anchorNode);
      if (!hasSelection) {
        const atBottom = (window.innerHeight + window.scrollY) >= document.body.offsetHeight - 40;
        const html = rows.map(e => {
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
          return `<div class="row"><span class="ts">${fmtTs(e.ts)}</span><span class="svc" style="color:${color}">${esc(e.service)}</span>${msHtml}<span class="${cls}">${esc(e.msg)}</span></div>`;
        }).join('');
        if (out.innerHTML !== html) {
          out.innerHTML = html;
          if (atBottom) window.scrollTo(0, document.body.scrollHeight);
        }
      }
      document.getElementById('meta').textContent = showTiming && avg != null ? `${rows.length} lines · avg ${avg}ms` : `${rows.length} lines`;
    } catch (e) {
      document.getElementById('meta').textContent = 'offline';
    }
  }

  document.getElementById('deployBtn').onclick = async () => {
    if (svc === 'all') return;
    document.getElementById('deployBtn').disabled = true;
    document.getElementById('deployStatus').textContent = `starting ${svc}...`;
    await fetch(`${base}/api/deploy?service=${svc}`, { method: 'POST' });
    load();
  };

  document.getElementById('copyLogs').onclick = () => {
    const text = lastRows.map(e => `${fmtTs(e.ts)} ${e.service.toUpperCase()} ${e.ms != null ? fmtMs(e.ms) + ' ' : ''}${e.msg}`).join('\n');
    copyText(text, document.getElementById('copyLogs'));
  };
  document.getElementById('copyFile').onclick = () => {
    copyText(document.getElementById('fileContent').textContent, document.getElementById('copyFile'));
  };

  document.getElementById('filesBtn').onclick = () => toggleFiles();
  document.getElementById('closeFiles').onclick = () => toggleFiles(false);
  document.getElementById('fileFilter').oninput = renderFileList;
  document.getElementById('fileItems').onclick = e => {
    const item = e.target.closest('.fitem[data-path]');
    if (item) openFile(item.dataset.path);
  };

  document.getElementById('tabs').onclick = e => {
    const btn = e.target.closest('button[data-svc]');
    if (!btn) return;
    svc = btn.dataset.svc;
    activeFile = '';
    document.getElementById('filePath').textContent = 'select a file';
    document.getElementById('fileContent').textContent = '';
    document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('active', b === btn));
    if (filesOpen && svc !== 'all') loadFiles();
    load();
  };
  document.getElementById('q').oninput = load;
  document.getElementById('reqOnly').onchange = load;
  document.getElementById('timing').onchange = load;
  document.getElementById('refresh').onclick = load;
  document.getElementById('live').onchange = e => {
    if (e.target.checked) timer = setInterval(load, 3000);
    else clearInterval(timer);
  };

  load();
  timer = setInterval(load, 3000);
</script>
</body>
</html>
"""


def render_html() -> bytes:
    tabs = "\n    ".join(
        f'<button data-svc="{s["id"]}"><span class="dot" id="dot-{s["id"]}"></span>{s["id"]}</button>'
        for s in SERVICE_LIST
    )
    html = (
        HTML_TEMPLATE.replace("__TITLE__", TITLE)
        .replace("__TABS__", tabs)
        .replace("__SVC_IDS__", json.dumps([s["id"] for s in SERVICE_LIST]))
        .replace("__REPO_SVCS__", json.dumps(list(REPO_DIRS.keys())))
    )
    return html.encode("utf-8")


HTML_BYTES = render_html()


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
                self.send_json(403, {"error": "admin required"})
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
        if parsed.path.endswith("/api/files"):
            _, is_admin = _allowed_services(self.headers)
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
            _, is_admin = _allowed_services(self.headers)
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

        allowed_list, is_admin = _allowed_services(self.headers)
        allowed_ids = {s["id"] for s in allowed_list}

        if parsed.path.endswith("/api/config"):
            self.send_json(
                200,
                {
                    "title": TITLE,
                    "services": [s["id"] for s in allowed_list],
                    "repo_services": [s["id"] for s in allowed_list if s["id"] in REPO_DIRS] if is_admin else [],
                },
            )
            return

        if parsed.path.endswith("/api/stats"):
            raw_svcs = qs.get("services", qs.get("service", ["all"]))[0]
            time_range = qs.get("range", ["1h"])[0].strip().lower()
            try:
                tail = max(100, min(10000, int(qs.get("tail", ["2000"])[0])))
            except ValueError:
                tail = 2000
            self.send_json(200, compute_stats(allowed_ids, raw_svcs=raw_svcs, tail=tail, time_range=time_range))
            return

        if parsed.path.endswith("/api/logs"):
            raw_svcs = qs.get("services", qs.get("service", ["all"]))[0]
            try:
                tail = max(10, min(1000, int(qs.get("tail", ["250"])[0])))
            except ValueError:
                tail = 250
            if raw_svcs == "all":
                targets = list(allowed_ids)
            else:
                targets = [s.strip() for s in raw_svcs.split(",") if s.strip() in allowed_ids]
            entries = []
            for sid in targets:
                entries.extend(get_logs(sid, tail))
            entries.sort(key=lambda e: e["ts"])
            status = {k: v for k, v in get_status().items() if k in allowed_ids}
            self.send_json(200, {"status": status, "logs": entries[-tail:], "deploy": deploy_state if is_admin else {}})
            return

        if os.path.isdir(STATIC_DIR):
            rel = parsed.path.lstrip("/")
            if rel.startswith("backend/lets/logs/"):
                rel = rel[len("backend/lets/logs/"):]
            if rel and ".." not in rel:
                candidate = os.path.realpath(os.path.join(STATIC_DIR, rel))
                if candidate.startswith(os.path.realpath(STATIC_DIR) + os.sep) and os.path.isfile(candidate):
                    ctype, _ = mimetypes.guess_type(candidate)
                    data = open(candidate, "rb").read()
                    self.send_response(200)
                    self.send_header("Content-Type", ctype or "application/octet-stream")
                    self.end_headers()
                    self.wfile.write(data)
                    return
            index_path = os.path.join(STATIC_DIR, "index.html")
            if os.path.isfile(index_path):
                data = open(index_path, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(data)
                return

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(HTML_BYTES)



import mimetypes

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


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



UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
NUM_SEG_RE = re.compile(r"/\d+(?=/|$)")


def _normalize_path(uri: str) -> str:
    path = uri.split("?", 1)[0]
    path = UUID_RE.sub(":id", path)
    path = NUM_SEG_RE.sub("/:id", path)
    return path


def _percentile(sorted_vals: list[float], pct: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 1)
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac, 1)


def _stats_summary(values: list[float]) -> dict:
    if not values:
        return {"avg": None, "p50": None, "p95": None, "p99": None, "min": None, "max": None}
    s = sorted(values)
    return {
        "avg": round(sum(s) / len(s), 1),
        "p50": _percentile(s, 50),
        "p95": _percentile(s, 95),
        "p99": _percentile(s, 99),
        "min": round(s[0], 1),
        "max": round(s[-1], 1),
    }


RANGE_SECONDS = {
    "15m": 15 * 60,
    "1h": 60 * 60,
    "6h": 6 * 60 * 60,
    "24h": 24 * 60 * 60,
    "7d": 7 * 24 * 60 * 60,
}


def compute_stats(
    allowed_ids: set[str],
    raw_svcs: str = "all",
    tail: int = 2000,
    time_range: str = "1h",
) -> dict:
    """Compute executive request, status, latency, RPM, and endpoint stats."""
    import time as _time

    if raw_svcs == "all":
        target_ids = sorted(allowed_ids)
    else:
        target_ids = sorted({s.strip() for s in raw_svcs.split(",") if s.strip() in allowed_ids})
    target_set = set(target_ids)
    records: list[dict] = []

    now_ts = _time.time()
    range_sec = RANGE_SECONDS.get(time_range)
    since_ts = int(now_ts - range_sec) if range_sec else None
    effective_tail = 10000 if since_ts is not None else tail
    since_qs = f"&since={since_ts}" if since_ts is not None else ""

    caddy_svcs: set[str] = set()
    if CADDY_CONTAINER:
        try:
            raw = docker_get(f"/containers/{CADDY_CONTAINER}/logs?stdout=1&stderr=1&tail={effective_tail}{since_qs}")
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
                uri = req.get("uri", "")
                svc_id = match_service_by_uri(uri)
                if not svc_id or svc_id not in target_set:
                    continue
                caddy_svcs.add(svc_id)
                records.append(
                    {
                        "ts": float(obj.get("ts", 0)),
                        "service": svc_id,
                        "method": req.get("method", "GET"),
                        "path": _normalize_path(uri),
                        "status": int(obj.get("status", 0)),
                        "ms": round(float(obj["duration"]) * 1000, 1),
                    }
                )
        except Exception:
            pass

    for sid in target_ids:
        if sid in caddy_svcs or sid in SERVICE_FILTERS or sid == "caddy":
            continue
        if any(s_id == sid for s_id, _ in PATH_PREFIXES):
            continue
        cname = SERVICES.get(sid)
        if not cname:
            continue
        try:
            raw = docker_get(
                f"/containers/{cname}/logs?stdout=1&stderr=1&tail={min(effective_tail, 3000)}{since_qs}&timestamps=1"
            )
            for line in demux_docker_logs(raw):
                ts, _, msg = line.partition(" ")
                m = REQ_RE.search(msg)
                if not m:
                    continue
                records.append(
                    {
                        "ts": parse_iso_ts(ts),
                        "service": sid,
                        "method": m.group(1),
                        "path": _normalize_path(m.group(2)),
                        "status": int(m.group(3)),
                        "ms": None,
                    }
                )
        except Exception:
            pass

    records.sort(key=lambda r: r["ts"])
    total = len(records)
    s2 = sum(1 for r in records if 200 <= r["status"] < 300)
    s3 = sum(1 for r in records if 300 <= r["status"] < 400)
    s4 = sum(1 for r in records if 400 <= r["status"] < 500)
    s5 = sum(1 for r in records if r["status"] >= 500)
    success_rate = round(((total - s5) / total) * 100, 2) if total else 100.0
    ok_2xx_rate = round((s2 / total) * 100, 2) if total else 100.0
    err_5xx_rate = round((s5 / total) * 100, 2) if total else 0.0

    all_ms = [r["ms"] for r in records if r["ms"] is not None]
    latency = _stats_summary(all_ms)

    valid_ts = [r["ts"] for r in records if r["ts"] > 0]
    rpm = 0.0
    peak_rpm = 0
    span_minutes = 0.0
    buckets: list[dict] = []
    if since_ts is not None:
        t_min, t_max = float(since_ts), now_ts
        span_sec = max(60.0, t_max - t_min)
        span_minutes = round(span_sec / 60.0, 1)
        rpm = round(total / (span_sec / 60.0), 1) if total else 0.0
        per_min: dict[int, int] = {}
        for t in valid_ts:
            k = int(t // 60)
            per_min[k] = per_min.get(k, 0) + 1
        peak_rpm = max(per_min.values()) if per_min else 0

        num_buckets = 30
        b_size = span_sec / num_buckets
        b_counts = [0] * num_buckets
        b_errs = [0] * num_buckets
        for r in records:
            if r["ts"] < t_min or r["ts"] > t_max:
                continue
            idx = min(num_buckets - 1, max(0, int((r["ts"] - t_min) / b_size)))
            b_counts[idx] += 1
            if r["status"] >= 500:
                b_errs[idx] += 1
        label_fmt = "%d %b %H:%M" if range_sec and range_sec > 86400 else "%H:%M"
        for i in range(num_buckets):
            bt = datetime.fromtimestamp(t_min + i * b_size).strftime(label_fmt)
            buckets.append({"label": bt, "count": b_counts[i], "err": b_errs[i]})
    elif len(valid_ts) >= 2:
        t_min, t_max = valid_ts[0], valid_ts[-1]
        span_sec = max(1.0, t_max - t_min)
        span_minutes = round(span_sec / 60.0, 1)
        rpm = round(total / (span_sec / 60.0), 1)
        per_min = {}
        for t in valid_ts:
            k = int(t // 60)
            per_min[k] = per_min.get(k, 0) + 1
        peak_rpm = max(per_min.values()) if per_min else 0

        num_buckets = 30
        b_size = span_sec / num_buckets
        b_counts = [0] * num_buckets
        b_errs = [0] * num_buckets
        for r in records:
            if r["ts"] <= 0:
                continue
            idx = min(num_buckets - 1, int((r["ts"] - t_min) / b_size))
            b_counts[idx] += 1
            if r["status"] >= 500:
                b_errs[idx] += 1
        for i in range(num_buckets):
            bt = datetime.fromtimestamp(t_min + i * b_size).strftime("%H:%M")
            buckets.append({"label": bt, "count": b_counts[i], "err": b_errs[i]})
    elif len(valid_ts) == 1:
        rpm = 1.0
        peak_rpm = 1
        buckets.append({"label": datetime.fromtimestamp(valid_ts[0]).strftime("%H:%M"), "count": 1, "err": s5})

    by_svc_map: dict[str, dict] = {}
    for r in records:
        st = by_svc_map.setdefault(
            r["service"],
            {"service": r["service"], "count": 0, "s2": 0, "s4": 0, "s5": 0, "ms": []},
        )
        st["count"] += 1
        if 200 <= r["status"] < 300:
            st["s2"] += 1
        elif 400 <= r["status"] < 500:
            st["s4"] += 1
        elif r["status"] >= 500:
            st["s5"] += 1
        if r["ms"] is not None:
            st["ms"].append(r["ms"])

    by_service = []
    for st in sorted(by_svc_map.values(), key=lambda x: -x["count"]):
        lat = _stats_summary(st["ms"])
        by_service.append(
            {
                "service": st["service"],
                "count": st["count"],
                "share": round((st["count"] / total) * 100, 1) if total else 0.0,
                "s2": st["s2"],
                "s4": st["s4"],
                "s5": st["s5"],
                "avg_ms": lat["avg"],
                "p95_ms": lat["p95"],
            }
        )

    ep_map: dict[tuple[str, str, str], dict] = {}
    for r in records:
        key = (r["service"], r["method"], r["path"])
        ep = ep_map.setdefault(
            key,
            {"service": r["service"], "method": r["method"], "path": r["path"], "count": 0, "s4": 0, "s5": 0, "ms": []},
        )
        ep["count"] += 1
        if 400 <= r["status"] < 500:
            ep["s4"] += 1
        elif r["status"] >= 500:
            ep["s5"] += 1
        if r["ms"] is not None:
            ep["ms"].append(r["ms"])

    ep_list = []
    for ep in ep_map.values():
        lat = _stats_summary(ep["ms"])
        ep_list.append(
            {
                "service": ep["service"],
                "method": ep["method"],
                "path": ep["path"],
                "count": ep["count"],
                "s4": ep["s4"],
                "s5": ep["s5"],
                "avg_ms": lat["avg"],
                "p95_ms": lat["p95"],
            }
        )

    top_endpoints = sorted(ep_list, key=lambda x: -x["count"])[:8]
    slowest_endpoints = sorted(
        [e for e in ep_list if e["p95_ms"] is not None],
        key=lambda x: -x["p95_ms"],
    )[:8]

    status_map = {k: v for k, v in get_status().items() if k in target_set or (raw_svcs == "all" and k in allowed_ids)}
    running_cnt = sum(1 for v in status_map.values() if v.get("state") == "running")

    return {
        "range": time_range if range_sec else "all",
        "window_tail": tail,
        "span_minutes": span_minutes,
        "total": total,
        "status_counts": {"s2": s2, "s3": s3, "s4": s4, "s5": s5},
        "success_rate": success_rate,
        "ok_2xx_rate": ok_2xx_rate,
        "err_5xx_rate": err_5xx_rate,
        "latency": latency,
        "rpm": rpm,
        "peak_rpm": peak_rpm,
        "containers": {"running": running_cnt, "total": len(status_map)},
        "buckets": buckets,
        "by_service": by_service,
        "top_endpoints": top_endpoints,
        "slowest_endpoints": slowest_endpoints,
    }


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
