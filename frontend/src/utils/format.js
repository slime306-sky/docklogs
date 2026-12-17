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
