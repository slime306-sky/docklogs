import { useEffect, useRef, useState } from "react";
import { ArrowDown } from "lucide-react";
import { toast } from "react-toastify";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/States";
import { copyToClipboard, formatDuration, formatLogLine, formatTimestamp, getServiceColor } from "@/utils/format";
import { cn } from "@/utils/cn";

function classifyEntry(entry) {
  const status = entry?.status;
  const msg = entry?.msg || "";
  if (status >= 500 || /\b(ERROR|CRITICAL|FATAL)\b|Traceback|Exception/i.test(msg)) {
    return {
      text: "text-red-400",
      row: "bg-red-500/[0.06] border-l-2 border-l-red-500/70",
      statusBadge: "bg-red-500/15 text-red-400 border-red-500/30",
    };
  }
  if ((status >= 400 && status < 500) || /\b(WARN|WARNING)\b/i.test(msg)) {
    return {
      text: "text-amber-300",
      row: "bg-amber-500/[0.04] border-l-2 border-l-amber-500/60",
      statusBadge: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    };
  }
  if (status >= 300 && status < 400) {
    return {
      text: "text-sky-300",
      row: "",
      statusBadge: "bg-sky-500/15 text-sky-300 border-sky-500/30",
    };
  }
  if (status >= 200 && status < 300) {
    return {
      text: "text-emerald-400",
      row: "",
      statusBadge: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
    };
  }
  if (/\bDEBUG\b/i.test(msg)) {
    return { text: "text-muted-foreground", row: "", statusBadge: "" };
  }
  return { text: "text-foreground", row: "", statusBadge: "" };
}

function msToneClass(ms) {
  if (ms === null || ms === undefined) return "text-muted-foreground/50";
  if (ms >= 1000) return "font-semibold text-red-400";
  if (ms >= 200) return "text-amber-300";
  return "text-emerald-400";
}

export function LogStream({
  rows,
  showTiming,
  wrap,
  isLoading,
  isError,
  error,
  hasActiveFilters,
  onClearFilters,
  onRetry,
}) {
  const containerRef = useRef(null);
  const [showJump, setShowJump] = useState(false);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
    if (atBottom) {
      el.scrollTop = el.scrollHeight;
    }
  }, [rows]);

  const handleScroll = () => {
    const el = containerRef.current;
    if (!el) return;
    setShowJump(el.scrollHeight - el.scrollTop - el.clientHeight > 180);
  };

  const jumpToBottom = () => {
    const el = containerRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  };

  const handleRowClick = async (entry) => {
    if (window.getSelection()?.toString()) return;
    const ok = await copyToClipboard(formatLogLine(entry));
    if (ok) toast.success("Copied log line");
  };

  if (isError) {
    return <ErrorState title="Could not fetch container logs" message={error?.message} onRetry={onRetry} />;
  }

  return (
    <div className="relative flex flex-1 flex-col overflow-hidden rounded-lg border bg-card">
      <div
        ref={containerRef}
        onScroll={handleScroll}
        className="h-[calc(100svh-14.5rem)] overflow-auto p-2 font-mono text-xs"
      >
        {isLoading ? (
          <div className="space-y-2 p-2">
            {Array.from({ length: 14 }, (_, i) => (
              <Skeleton key={i} className="h-4 w-full" />
            ))}
          </div>
        ) : rows.length === 0 ? (
          <EmptyState
            className="border-0 py-16"
            title={hasActiveFilters ? "No log lines match your filters" : "No log lines available"}
            description={
              hasActiveFilters
                ? "Try clearing the search query or switching the level filter back to All."
                : "Selected containers have not produced output yet."
            }
            action={
              hasActiveFilters ? (
                <Button variant="outline" size="sm" onClick={onClearFilters}>
                  Clear filters
                </Button>
              ) : null
            }
          />
        ) : (
          <div className="divide-y divide-border/50">
            {rows.map((entry, idx) => {
              const svcTheme = getServiceColor(entry.service);
              const tone = classifyEntry(entry);
              return (
                <div
                  key={`${entry.ts}-${entry.service}-${idx}`}
                  onClick={() => handleRowClick(entry)}
                  title="Click to copy line"
                  className={cn(
                    "flex cursor-pointer items-baseline gap-2.5 rounded px-2 py-1 hover:bg-muted/50",
                    tone.row,
                    wrap ? "break-words whitespace-pre-wrap" : "whitespace-pre",
                  )}
                >
                  <span className="w-16 shrink-0 text-[11px] text-muted-foreground tabular-nums">
                    {formatTimestamp(entry.ts)}
                  </span>
                  <Badge
                    variant="outline"
                    className={cn(
                      "min-w-20 shrink-0 justify-center border px-1.5 py-0 font-mono text-[10px] font-semibold uppercase",
                      svcTheme.badge,
                    )}
                  >
                    {entry.service}
                  </Badge>
                  {entry.status ? (
                    <Badge
                      variant="outline"
                      className={cn(
                        "w-10 shrink-0 justify-center border px-1 py-0 font-mono text-[10px] tabular-nums",
                        tone.statusBadge || "border-border text-muted-foreground",
                      )}
                    >
                      {entry.status}
                    </Badge>
                  ) : null}
                  {showTiming && (
                    <span className={cn("w-14 shrink-0 text-right text-[11px] tabular-nums", msToneClass(entry.ms))}>
                      {formatDuration(entry.ms)}
                    </span>
                  )}
                  <span className={cn("min-w-0 flex-1", tone.text)}>{entry.msg}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {showJump && (
        <Button
          type="button"
          size="sm"
          className="absolute right-4 bottom-4 rounded-full shadow-lg"
          onClick={jumpToBottom}
        >
          <ArrowDown className="size-3.5" />
          Bottom
        </Button>
      )}
    </div>
  );
}

export default LogStream;
