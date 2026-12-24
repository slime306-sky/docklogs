const SERVICE_COLORS = [
  { badge: "bg-sky-500/15 text-sky-400 border-sky-500/30", dot: "bg-sky-400" },
  { badge: "bg-violet-500/15 text-violet-400 border-violet-500/30", dot: "bg-violet-400" },
  { badge: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30", dot: "bg-emerald-400" },
  { badge: "bg-pink-500/15 text-pink-400 border-pink-500/30", dot: "bg-pink-400" },
  { badge: "bg-amber-500/15 text-amber-400 border-amber-500/30", dot: "bg-amber-400" },
  { badge: "bg-cyan-500/15 text-cyan-400 border-cyan-500/30", dot: "bg-cyan-400" },
  { badge: "bg-orange-500/15 text-orange-400 border-orange-500/30", dot: "bg-orange-400" },
  { badge: "bg-indigo-500/15 text-indigo-400 border-indigo-500/30", dot: "bg-indigo-400" },
  { badge: "bg-rose-500/15 text-rose-400 border-rose-500/30", dot: "bg-rose-400" },
  { badge: "bg-lime-500/15 text-lime-400 border-lime-500/30", dot: "bg-lime-400" },
];

const SERVICE_COLOR_INDEX = {
  acm: 0,
  auth: 1,
  oms: 2,
  kathayati: 3,
  bitchiamcow: 4,
  tuni: 5,
  bhasma: 6,
  mahabharat: 7,
  gatekeeper: 8,
  caddy: 9,
  minecraft: 2,
};

export function getServiceColor(service) {
  const key = (service || "").toLowerCase();
  if (key.startsWith("mc-")) {
    return SERVICE_COLORS[2];
  }
  if (key in SERVICE_COLOR_INDEX) {
    return SERVICE_COLORS[SERVICE_COLOR_INDEX[key]];
  }
  let hash = 0;
  for (let i = 0; i < key.length; i += 1) {
    hash = (hash * 31 + key.charCodeAt(i)) >>> 0;
  }
  return SERVICE_COLORS[hash % SERVICE_COLORS.length];
}

export function formatTimestamp(ts) {
  if (!ts) return "";
  const d = new Date(ts);
  return Number.isNaN(d.getTime())
    ? ts.slice(11, 19)
    : d.toLocaleTimeString("en-GB", { hour12: false });
}

export function formatDuration(ms) {
  if (ms === null || ms === undefined) return "";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${Math.round(ms)}ms`;
}

export function formatLogLine(entry) {
  const ts = formatTimestamp(entry.ts);
  const svc = (entry.service || "").toUpperCase();
  const dur = entry.ms != null ? `${formatDuration(entry.ms)} ` : "";
  return `${ts} ${svc} ${dur}${entry.msg}`;
}

export async function copyToClipboard(text) {
  if (!text) return false;
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.className = "fixed opacity-0 pointer-events-none";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}
