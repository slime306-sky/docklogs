import {
  Activity,
  CheckCircle2,
  ClipboardCopy,
  Gauge,
  HelpCircle,
  Info,
  RefreshCw,
  Server,
  ShieldCheck,
  Timer,
  X,
} from "lucide-react";
import { toast } from "react-toastify";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/utils/cn";
import { copyToClipboard, getServiceColor } from "@/utils/format";

function fmtMs(ms) {
  if (ms == null) return "—";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${Math.round(ms)}ms`;
}

function speedLabel(ms) {
  if (ms == null) return { text: "No timing", tone: "muted" };
  if (ms < 100) return { text: "Very fast", tone: "ok" };
  if (ms < 300) return { text: "Fast", tone: "ok" };
  if (ms < 800) return { text: "Normal", tone: "info" };
  return { text: "Needs tuning", tone: "warn" };
}

function InfoTip({ text }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          className="inline-flex text-muted-foreground/70 transition-colors hover:text-foreground"
          aria-label={text}
        >
          <HelpCircle className="size-3" />
        </button>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs text-xs leading-relaxed">{text}</TooltipContent>
    </Tooltip>
  );
}

function KpiCard({ label, value, sub, icon: Icon, tone, tip, badge, onClick }) {
  const inner = (
    <CardContent className="px-3.5">
      <div className="flex items-center justify-between gap-1 text-[11px] font-medium text-muted-foreground">
        <span className="flex items-center gap-1 truncate">
          {label}
          {tip && <InfoTip text={tip} />}
        </span>
        {Icon && <Icon className="size-3.5 shrink-0 opacity-60" />}
      </div>
      <div className="mt-1.5 flex items-baseline gap-1.5">
        <span
          className={cn(
            "font-mono text-xl font-semibold tracking-tight tabular-nums",
            tone === "ok" && "text-emerald-700 dark:text-emerald-400",
            tone === "warn" && "text-amber-700 dark:text-amber-400",
            tone === "info" && "text-blue-700 dark:text-blue-400",
          )}
        >
          {value}
        </span>
        {badge && (
          <span
            className={cn(
              "rounded-full px-2 py-0.5 text-[10px] font-medium",
              badge.tone === "ok" && "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
              badge.tone === "info" && "bg-blue-500/10 text-blue-700 dark:text-blue-300",
              badge.tone === "warn" && "bg-amber-500/12 text-amber-700 dark:text-amber-300",
              badge.tone === "muted" && "bg-muted text-muted-foreground",
            )}
          >
            {badge.text}
          </span>
        )}
      </div>
      {sub && <div className="mt-1 truncate font-mono text-[11px] text-muted-foreground tabular-nums">{sub}</div>}
    </CardContent>
  );

  return (
    <Card
      className={cn(
        "gap-1.5 py-3 shadow-xs transition-all",
        onClick && "cursor-pointer hover:border-primary/40 hover:bg-accent/40",
      )}
    >
      {onClick ? (
        <button type="button" onClick={onClick} className="w-full text-left">
          {inner}
        </button>
      ) : (
        inner
      )}
    </Card>
  );
}

function TrafficChart({ buckets }) {
  if (!buckets.length) {
    return (
      <div className="flex h-[132px] items-center justify-center rounded-lg border border-dashed text-xs text-muted-foreground">
        No request traffic in this window yet
      </div>
    );
  }

  const maxBucket = Math.max(1, ...buckets.map((b) => b.count));
  const midBucket = Math.ceil(maxBucket / 2);
  const avgBucket = Math.round(buckets.reduce((a, b) => a + b.count, 0) / buckets.length);

  // Pick up to 6 evenly spaced time labels along the X-axis
  const labelCount = Math.min(6, buckets.length);
  const labelIndices = new Set();
  if (labelCount === 1) {
    labelIndices.add(0);
  } else {
    for (let i = 0; i < labelCount; i++) {
      labelIndices.add(Math.round((i * (buckets.length - 1)) / (labelCount - 1)));
    }
  }

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-stretch gap-2">
        {/* Y-axis numbers */}
        <div className="flex h-[104px] w-8 shrink-0 flex-col justify-between text-right font-mono text-[10px] text-muted-foreground tabular-nums">
          <span>{maxBucket}</span>
          <span>{midBucket}</span>
          <span>0</span>
        </div>

        {/* Chart area with subtle gridlines */}
        <div className="relative h-[104px] flex-1">
          <div className="pointer-events-none absolute inset-0 flex flex-col justify-between">
            <div className="border-t border-dashed border-border" />
            <div className="border-t border-dashed border-border" />
            <div className="border-t border-border" />
          </div>
          <svg className="relative block h-full w-full" viewBox="0 0 600 100" preserveAspectRatio="none">
            {buckets.map((b, i) => {
              const bw = 600 / buckets.length;
              const bh = Math.max(b.count ? 3 : 0, (b.count / maxBucket) * 96);
              const fillClass = b.err > 0 ? "fill-amber-500" : "fill-blue-500 dark:fill-sky-400";
              return (
                <rect
                  key={`${b.label}-${i}`}
                  x={i * bw + 1.5}
                  y={100 - bh}
                  width={Math.max(2, bw - 3)}
                  height={bh}
                  rx={2}
                  className={cn(fillClass, "transition-opacity hover:opacity-100")}
                  opacity={b.count ? 0.8 : 0.08}
                >
                  <title>{`${b.label}: ${b.count} requests${b.err ? ` (${b.err} need review)` : ""}`}</title>
                </rect>
              );
            })}
          </svg>
        </div>
      </div>

      {/* X-axis time labels */}
      <div className="flex items-center justify-between pl-10 font-mono text-[10px] text-muted-foreground tabular-nums">
        {buckets
          .filter((_, idx) => labelIndices.has(idx))
          .map((b, i) => (
            <span key={`${b.label}-${i}`}>{b.label}</span>
          ))}
      </div>

      {/* Subtle legend */}
      <div className="flex flex-wrap items-center justify-between gap-2 pl-10 pt-0.5 text-[11px] text-muted-foreground">
        <div className="flex items-center gap-3">
          <span className="flex items-center gap-1.5">
            <span className="inline-block size-2 rounded-xs bg-blue-500 dark:bg-sky-400" />
            Normal traffic
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block size-2 rounded-xs bg-amber-500" />
            Has 5xx
          </span>
        </div>
        <span className="font-mono tabular-nums">
          avg {avgBucket}/slice · peak {maxBucket}/slice
        </span>
      </div>
    </div>
  );
}

const RANGE_OPTIONS = [
  { value: "15m", label: "Last 15m" },
  { value: "1h", label: "Last 1h" },
  { value: "6h", label: "Last 6h" },
  { value: "24h", label: "Last 24h" },
  { value: "7d", label: "Last 7d" },
  { value: "all", label: "All logs" },
];

export function StatsPanel({
  data,
  isLoading,
  isFetching,
  range = "1h",
  onRangeChange,
  tail,
  onTailChange,
  onRefresh,
  onClose,
  onFilterService,
  onFilterEndpoint,
  onFilterLevel,
  selectionLabel,
  lastUpdated,
}) {
  if (isLoading && !data) {
    return (
      <div className="flex flex-col gap-2.5 rounded-xl border bg-card/60 p-3 shadow-xs">
        <Skeleton className="h-11 w-full rounded-lg" />
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-[86px] w-full rounded-lg" />
          ))}
        </div>
      </div>
    );
  }

  const sc = data?.status_counts ?? { s2: 0, s3: 0, s4: 0, s5: 0 };
  const lat = data?.latency ?? {};
  const total = data?.total ?? 0;
  const safeTotal = Math.max(1, total);
  const buckets = data?.buckets ?? [];
  const byService = data?.by_service ?? [];
  const topEndpoints = data?.top_endpoints ?? [];
  const slowestEndpoints = data?.slowest_endpoints ?? [];
  const containers = data?.containers ?? { running: 0, total: 0 };

  const allRunning = containers.total > 0 && containers.running === containers.total;
  const healthy = sc.s5 === 0 && allRunning;
  const avgSpeed = speedLabel(lat.avg);
  const p95Speed = speedLabel(lat.p95);

  const srTone = data?.success_rate >= 99 ? "ok" : data?.success_rate >= 95 ? "info" : "warn";
  const errTone = sc.s5 === 0 ? "ok" : "warn";
  const ctrTone = allRunning ? "ok" : "warn";

  const bannerText = healthy
    ? `All systems healthy · 0 server errors · Avg response is ${avgSpeed.text.toLowerCase()} (${fmtMs(lat.avg)})`
    : sc.s5 > 0
      ? `Heads up: ${sc.s5} response${sc.s5 === 1 ? "" : "s"} (${data?.err_5xx_rate}%) need review in this window`
      : `Notice: ${containers.running}/${containers.total} containers currently running`;

  const handleCopyReport = async () => {
    const lines = [
      `System Status Report (${selectionLabel})`,
      `Health: ${healthy ? "HEALTHY" : "NEEDS REVIEW"}`,
      `Window: ${range === "all" ? `last ${tail} logs` : `last ${range}`} (~${data?.span_minutes ?? 0}m)`,
      `Total Requests: ${total.toLocaleString()} (${sc.s2} OK, ${sc.s4} client 4xx, ${sc.s5} server 5xx)`,
      `Success Rate: ${data?.success_rate ?? 100}% (non-5xx) | 2xx Rate: ${data?.ok_2xx_rate ?? 100}%`,
      `Latency: avg ${fmtMs(lat.avg)} | p50 ${fmtMs(lat.p50)} | p95 ${fmtMs(lat.p95)} | p99 ${fmtMs(lat.p99)}`,
      `Throughput: ${data?.rpm ?? 0} req/min (peak ${data?.peak_rpm ?? 0} req/min)`,
      `Containers: ${containers.running}/${containers.total} running`,
      "",
      "Per Service:",
      ...byService.map(
        (s) => `  - ${s.service.toUpperCase()}: ${s.count} reqs (${s.share}%)${s.avg_ms != null ? `, avg ${fmtMs(s.avg_ms)}` : ""}${s.s5 ? `, ${s.s5} need review` : ""}`,
      ),
    ];
    const ok = await copyToClipboard(lines.join("\n"));
    if (ok) toast.success("Copied status summary report");
  };

  return (
    <section className="flex flex-col gap-3 rounded-xl border bg-muted/30 p-3 sm:p-4">
      {/* Calm, non-scary executive status banner */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-card px-3.5 py-2.5 shadow-xs">
        <div className="flex items-center gap-2.5 text-xs font-medium text-foreground sm:text-sm">
          <span
            className={cn(
              "flex size-6 shrink-0 items-center justify-center rounded-full",
              healthy
                ? "bg-emerald-500/12 text-emerald-700 dark:text-emerald-400"
                : "bg-amber-500/12 text-amber-700 dark:text-amber-400",
            )}
          >
            {healthy ? <ShieldCheck className="size-3.5" /> : <Info className="size-3.5" />}
          </span>
          <span>{bannerText}</span>
          <Badge variant="secondary" className="hidden font-mono text-[10px] sm:inline-flex">
            {selectionLabel}
          </Badge>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {lastUpdated && (
            <span className="mr-1 hidden font-mono text-[11px] text-muted-foreground md:inline">
              updated {lastUpdated}
            </span>
          )}
          <Select value={range} onValueChange={onRangeChange}>
            <SelectTrigger size="sm" className="h-7 w-[112px] bg-background font-mono text-xs text-foreground">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {RANGE_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {range === "all" && (
            <Select value={String(tail)} onValueChange={(v) => onTailChange(Number(v))}>
              <SelectTrigger size="sm" className="h-7 w-[104px] bg-background font-mono text-xs text-foreground">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="500">last 500</SelectItem>
                <SelectItem value="2000">last 2000</SelectItem>
                <SelectItem value="5000">last 5000</SelectItem>
              </SelectContent>
            </Select>
          )}
          <Button variant="outline" size="sm" className="h-7 bg-background text-xs text-foreground" onClick={handleCopyReport}>
            <ClipboardCopy className="size-3.5" />
            <span className="hidden sm:inline">Copy report</span>
          </Button>
          <Button
            variant="outline"
            size="icon-sm"
            className="size-7 bg-background text-foreground"
            onClick={onRefresh}
            title="Refresh stats"
          >
            <RefreshCw className={cn("size-3.5", isFetching && "animate-spin")} />
          </Button>
          <Button variant="ghost" size="icon-sm" className="size-7 text-foreground" onClick={onClose} title="Hide stats (S)">
            <X className="size-3.5" />
          </Button>
        </div>
      </div>

      {/* Primary KPI Cards */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 xl:grid-cols-6">
        <KpiCard
          label="Total Requests"
          value={total.toLocaleString()}
          sub={`${sc.s2} OK · ${sc.s4} 4xx · ${sc.s5} 5xx`}
          icon={Activity}
          tip="Total HTTP requests recorded in the selected log window across the selected service(s)."
        />
        <KpiCard
          label="Reliability"
          value={`${data?.success_rate ?? 100}%`}
          sub={`${data?.ok_2xx_rate ?? 100}% returned 2xx OK`}
          icon={CheckCircle2}
          tone={srTone}
          tip="Percentage of requests that completed without a server error (5xx). 99%+ is considered healthy."
        />
        <KpiCard
          label="Needs Review"
          value={sc.s5}
          sub={sc.s5 === 0 ? "0 server errors" : `${data?.err_5xx_rate ?? 0}% (click to inspect)`}
          icon={Info}
          tone={errTone}
          tip="5xx responses that had an unexpected server error. Click this card to filter the logs to them."
          onClick={sc.s5 > 0 && onFilterLevel ? () => onFilterLevel("err") : undefined}
        />
        <KpiCard
          label="Avg Speed"
          value={fmtMs(lat.avg)}
          badge={avgSpeed}
          sub={`typical (p50): ${fmtMs(lat.p50)}`}
          icon={Timer}
          tip="Average time for the server to answer a request. Lower is better (under 200ms feels instant)."
        />
        <KpiCard
          label="Peak Speed (p95)"
          value={fmtMs(lat.p95)}
          badge={p95Speed}
          sub={`slowest 1%: ${fmtMs(lat.p99)}`}
          icon={Gauge}
          tip="95% of all requests finished faster than this time — the best measure of worst-case user experience."
        />
        <KpiCard
          label="Containers"
          value={`${containers.running}/${containers.total}`}
          sub={`peak ${data?.peak_rpm ?? 0} req/min`}
          icon={Server}
          tone={ctrTone}
          tip="How many backend containers are currently running, plus peak requests per minute handled."
        />
      </div>

      {/* Traffic Chart (with X-axis times & Y-axis counts) + Service Breakdown */}
      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-[1.35fr_1fr]">
        <Card className="gap-2.5 py-3 shadow-xs">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              Traffic Over Time
              <InfoTip text="Each bar shows request volume in a time slice. Hover any bar to see the exact time and request count." />
            </CardTitle>
            <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
              {range === "all"
                ? data?.span_minutes > 0
                  ? `~${data.span_minutes}m span`
                  : ""
                : `last ${range}`}
            </span>
          </CardHeader>
          <CardContent className="px-3.5">
            <TrafficChart buckets={buckets} />
          </CardContent>
        </Card>

        <Card className="gap-2.5 py-3 shadow-xs">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              Responses &amp; Services
              <InfoTip text="Click any status pill or service bar to instantly filter the logs below." />
            </CardTitle>
            <span className="font-mono text-[11px] text-muted-foreground">{byService.length} active</span>
          </CardHeader>
          <CardContent className="flex flex-col gap-2.5 px-3.5">
            <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-muted">
              <div className="bg-emerald-500 transition-all" style={{ width: `${(sc.s2 / safeTotal) * 100}%` }} />
              <div className="bg-blue-400 transition-all" style={{ width: `${(sc.s4 / safeTotal) * 100}%` }} />
              <div className="bg-amber-500 transition-all" style={{ width: `${(sc.s5 / safeTotal) * 100}%` }} />
            </div>
            <div className="flex flex-wrap gap-1.5 font-mono text-[11px] tabular-nums">
              <button
                type="button"
                onClick={() => onFilterLevel?.("ok")}
                className="rounded-md border bg-background px-2 py-0.5 text-emerald-700 transition-colors hover:bg-emerald-500/10 dark:text-emerald-300"
                title="Filter logs to successful 2xx responses"
              >
                ● OK (2xx): {sc.s2}
              </button>
              <button
                type="button"
                onClick={() => onFilterLevel?.("warn")}
                className="rounded-md border bg-background px-2 py-0.5 text-blue-700 transition-colors hover:bg-blue-500/10 dark:text-blue-300"
                title="Filter logs to client validation / auth responses (4xx)"
              >
                ● Client (4xx): {sc.s4}
              </button>
              <button
                type="button"
                onClick={() => onFilterLevel?.("err")}
                className="rounded-md border bg-background px-2 py-0.5 text-amber-700 transition-colors hover:bg-amber-500/10 dark:text-amber-300"
                title="Filter logs to server responses needing review (5xx)"
              >
                ● Review (5xx): {sc.s5}
              </button>
            </div>
            <div className="flex flex-col gap-1">
              {byService.slice(0, 6).map((s) => {
                const color = getServiceColor(s.service);
                return (
                  <button
                    key={s.service}
                    type="button"
                    onClick={() => onFilterService?.(s.service)}
                    title={`Click to view only ${s.service} logs`}
                    className="grid grid-cols-[72px_1fr_118px] items-center gap-2 rounded-md px-1 py-0.5 text-left font-mono text-[11px] transition-colors hover:bg-accent"
                  >
                    <span className="truncate font-medium uppercase" style={{ color }}>
                      {s.service}
                    </span>
                    <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full rounded-full transition-all"
                        style={{ width: `${s.share}%`, backgroundColor: color }}
                      />
                    </div>
                    <span className="text-right whitespace-nowrap text-muted-foreground tabular-nums">
                      {s.count} ({s.share}%){s.avg_ms != null ? ` · ${fmtMs(s.avg_ms)}` : ""}
                    </span>
                  </button>
                );
              })}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Clickable Top & Slowest Endpoints */}
      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
        <Card className="gap-1.5 py-3 shadow-xs">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="text-xs font-medium text-muted-foreground">
              Most Used Endpoints
            </CardTitle>
            <span className="font-mono text-[10px] text-muted-foreground">click row to filter logs</span>
          </CardHeader>
          <CardContent className="px-3.5">
            <table className="w-full border-collapse font-mono text-[11px] tabular-nums">
              <tbody>
                {topEndpoints.length ? (
                  topEndpoints.map((e) => (
                    <tr
                      key={`${e.service}-${e.method}-${e.path}`}
                      onClick={() => onFilterEndpoint?.(e.service, e.path)}
                      title="Click to filter logs to this endpoint"
                      className="cursor-pointer border-b transition-colors last:border-0 hover:bg-accent/60"
                    >
                      <td className="py-1.5 pr-2 pl-1 font-semibold text-muted-foreground">{e.method}</td>
                      <td className="w-full max-w-0 truncate py-1.5 pr-2">
                        <span className="mr-1.5 uppercase" style={{ color: getServiceColor(e.service) }}>
                          {e.service}
                        </span>
                        {e.path}
                      </td>
                      <td className="py-1.5 pl-2 text-right whitespace-nowrap font-medium text-foreground">{e.count}</td>
                      <td className="py-1.5 pl-2.5 text-right whitespace-nowrap text-muted-foreground">{fmtMs(e.avg_ms)}</td>
                      <td className="py-1.5 pr-1 pl-2.5 text-right whitespace-nowrap">
                        {e.s5 > 0 ? (
                          <span className="text-amber-700 dark:text-amber-400">{e.s5} review</span>
                        ) : e.s4 > 0 ? (
                          <span className="text-blue-700 dark:text-blue-400">{e.s4}×4xx</span>
                        ) : (
                          <span className="text-emerald-700/80 dark:text-emerald-400/80">ok</span>
                        )}
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td className="py-3 text-muted-foreground">No endpoint data yet</td>
                  </tr>
                )}
              </tbody>
            </table>
          </CardContent>
        </Card>

        <Card className="gap-1.5 py-3 shadow-xs">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              Slowest Endpoints
              <InfoTip text="Sorted by p95 (worst-case response time for 95% of users). Click any row to inspect its logs." />
            </CardTitle>
            <span className="font-mono text-[10px] text-muted-foreground">p95 · avg · hits</span>
          </CardHeader>
          <CardContent className="px-3.5">
            <table className="w-full border-collapse font-mono text-[11px] tabular-nums">
              <tbody>
                {slowestEndpoints.length ? (
                  slowestEndpoints.map((e) => (
                    <tr
                      key={`${e.service}-${e.method}-${e.path}`}
                      onClick={() => onFilterEndpoint?.(e.service, e.path)}
                      title="Click to filter logs to this endpoint"
                      className="cursor-pointer border-b transition-colors last:border-0 hover:bg-accent/60"
                    >
                      <td className="py-1.5 pr-2 pl-1 font-semibold text-muted-foreground">{e.method}</td>
                      <td className="w-full max-w-0 truncate py-1.5 pr-2">
                        <span className="mr-1.5 uppercase" style={{ color: getServiceColor(e.service) }}>
                          {e.service}
                        </span>
                        {e.path}
                      </td>
                      <td
                        className={cn(
                          "py-1.5 pl-2 text-right whitespace-nowrap font-medium",
                          e.p95_ms >= 800
                            ? "text-amber-700 dark:text-amber-400"
                            : "text-foreground",
                        )}
                      >
                        {fmtMs(e.p95_ms)}
                      </td>
                      <td className="py-1.5 pl-2.5 text-right whitespace-nowrap text-muted-foreground">{fmtMs(e.avg_ms)}</td>
                      <td className="py-1.5 pr-1 pl-2.5 text-right whitespace-nowrap text-muted-foreground">{e.count}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td className="py-3 text-muted-foreground">No timing data yet</td>
                  </tr>
                )}
              </tbody>
            </table>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}

export default StatsPanel;
