import { Activity, AlertTriangle, CheckCircle2, Gauge, RefreshCw, Server, Timer, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/utils/cn";
import { getServiceColor } from "@/utils/format";

function fmtMs(ms) {
  if (ms == null) return "—";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${Math.round(ms)}ms`;
}

function KpiCard({ label, value, sub, icon: Icon, tone }) {
  return (
    <Card className="gap-1.5 py-3 shadow-none">
      <CardContent className="px-3.5">
        <div className="flex items-center justify-between text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
          <span>{label}</span>
          {Icon && <Icon className="size-3.5 opacity-70" />}
        </div>
        <div
          className={cn(
            "mt-1 font-mono text-xl font-semibold tracking-tight tabular-nums",
            tone === "ok" && "text-emerald-600 dark:text-emerald-400",
            tone === "warn" && "text-amber-600 dark:text-amber-400",
            tone === "bad" && "text-destructive",
          )}
        >
          {value}
        </div>
        {sub && <div className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground tabular-nums">{sub}</div>}
      </CardContent>
    </Card>
  );
}

export function StatsPanel({
  data,
  isLoading,
  isFetching,
  tail,
  onTailChange,
  onRefresh,
  onClose,
  selectionLabel,
}) {
  if (isLoading && !data) {
    return (
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 xl:grid-cols-7">
        {Array.from({ length: 7 }).map((_, i) => (
          <Skeleton key={i} className="h-[82px] w-full rounded-lg" />
        ))}
      </div>
    );
  }

  const sc = data?.status_counts ?? { s2: 0, s3: 0, s4: 0, s5: 0 };
  const lat = data?.latency ?? {};
  const total = data?.total ?? 0;
  const safeTotal = Math.max(1, total);
  const buckets = data?.buckets ?? [];
  const maxBucket = Math.max(1, ...buckets.map((b) => b.count));
  const byService = data?.by_service ?? [];
  const topEndpoints = data?.top_endpoints ?? [];
  const slowestEndpoints = data?.slowest_endpoints ?? [];
  const containers = data?.containers ?? { running: 0, total: 0 };

  const srTone = data?.success_rate >= 99 ? "ok" : data?.success_rate >= 95 ? "warn" : "bad";
  const errTone = sc.s5 === 0 ? "ok" : "bad";
  const ctrTone = containers.running === containers.total ? "ok" : "warn";

  return (
    <section className="flex flex-col gap-2.5 rounded-xl border bg-muted/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold tracking-wider uppercase">Live Traffic &amp; Reliability</span>
          <Badge variant="secondary" className="font-mono text-[10px]">
            {selectionLabel}
          </Badge>
          <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
            {total.toLocaleString()} reqs{data?.span_minutes ? ` · ~${data.span_minutes}m window` : ""}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <Select value={String(tail)} onValueChange={(v) => onTailChange(Number(v))}>
            <SelectTrigger size="sm" className="h-7 w-[112px] font-mono text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="500">last 500</SelectItem>
              <SelectItem value="2000">last 2000</SelectItem>
              <SelectItem value="5000">last 5000</SelectItem>
            </SelectContent>
          </Select>
          <Button variant="outline" size="icon-sm" className="size-7" onClick={onRefresh} title="Refresh stats">
            <RefreshCw className={cn("size-3.5", isFetching && "animate-spin")} />
          </Button>
          <Button variant="ghost" size="icon-sm" className="size-7" onClick={onClose} title="Hide stats">
            <X className="size-3.5" />
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-7">
        <KpiCard
          label="Requests"
          value={total.toLocaleString()}
          sub={`${sc.s2} 2xx · ${sc.s4} 4xx · ${sc.s5} 5xx`}
          icon={Activity}
        />
        <KpiCard
          label="Success Rate"
          value={`${data?.success_rate ?? 100}%`}
          sub={`non-5xx · ${data?.ok_2xx_rate ?? 100}% 2xx`}
          icon={CheckCircle2}
          tone={srTone}
        />
        <KpiCard
          label="5xx Errors"
          value={sc.s5}
          sub={`${data?.err_5xx_rate ?? 0}% error rate`}
          icon={AlertTriangle}
          tone={errTone}
        />
        <KpiCard
          label="Avg Latency"
          value={fmtMs(lat.avg)}
          sub={`p50 ${fmtMs(lat.p50)} · min ${fmtMs(lat.min)}`}
          icon={Timer}
        />
        <KpiCard
          label="p95 / p99"
          value={fmtMs(lat.p95)}
          sub={`p99 ${fmtMs(lat.p99)} · max ${fmtMs(lat.max)}`}
          icon={Gauge}
        />
        <KpiCard
          label="Throughput"
          value={
            <>
              {data?.rpm ?? 0} <span className="text-xs font-normal text-muted-foreground">rpm</span>
            </>
          }
          sub={`peak ${data?.peak_rpm ?? 0} rpm`}
          icon={Activity}
        />
        <KpiCard
          label="Containers"
          value={`${containers.running}/${containers.total}`}
          sub="running services"
          icon={Server}
          tone={ctrTone}
        />
      </div>

      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-[1.3fr_1fr]">
        <Card className="gap-2 py-3 shadow-none">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
              Request Volume (30 buckets)
            </CardTitle>
            {buckets.length > 0 && (
              <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                {buckets[0].label} → {buckets[buckets.length - 1].label} · max {maxBucket}
              </span>
            )}
          </CardHeader>
          <CardContent className="px-3.5">
            {buckets.length > 0 ? (
              <svg className="block h-[84px] w-full" viewBox="0 0 600 84" preserveAspectRatio="none">
                {buckets.map((b, i) => {
                  const bw = 596 / buckets.length;
                  const bh = Math.max(b.count ? 2.5 : 0, (b.count / maxBucket) * 76);
                  return (
                    <rect
                      key={`${b.label}-${i}`}
                      x={2 + i * bw}
                      y={82 - bh}
                      width={Math.max(2, bw - 2.5)}
                      height={bh}
                      rx={1.5}
                      className={b.err > 0 ? "fill-destructive" : "fill-primary"}
                      opacity={b.count ? 0.85 : 0.12}
                    >
                      <title>{`${b.label}: ${b.count} reqs (${b.err} 5xx)`}</title>
                    </rect>
                  );
                })}
              </svg>
            ) : (
              <div className="flex h-[84px] items-center justify-center font-mono text-xs text-muted-foreground">
                No request traffic in window
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="gap-2 py-3 shadow-none">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
              Status &amp; Service Breakdown
            </CardTitle>
            <span className="font-mono text-[11px] text-muted-foreground">{byService.length} active</span>
          </CardHeader>
          <CardContent className="flex flex-col gap-2.5 px-3.5">
            <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-muted">
              <div className="bg-emerald-500 transition-all" style={{ width: `${(sc.s2 / safeTotal) * 100}%` }} />
              <div className="bg-amber-500 transition-all" style={{ width: `${(sc.s4 / safeTotal) * 100}%` }} />
              <div className="bg-destructive transition-all" style={{ width: `${(sc.s5 / safeTotal) * 100}%` }} />
            </div>
            <div className="flex flex-wrap gap-3 font-mono text-[11px] tabular-nums">
              <span className="text-emerald-600 dark:text-emerald-400">● 2xx: {sc.s2}</span>
              <span className="text-amber-600 dark:text-amber-400">● 4xx: {sc.s4}</span>
              <span className="text-destructive">● 5xx: {sc.s5}</span>
            </div>
            <div className="flex flex-col gap-1.5">
              {byService.slice(0, 6).map((s) => {
                const color = getServiceColor(s.service);
                return (
                  <div key={s.service} className="grid grid-cols-[68px_1fr_118px] items-center gap-2 font-mono text-[11px]">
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
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
        <Card className="gap-1.5 py-3 shadow-none">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
              Top Endpoints
            </CardTitle>
            <span className="font-mono text-[10px] text-muted-foreground">hits · avg · err</span>
          </CardHeader>
          <CardContent className="px-3.5">
            <table className="w-full border-collapse font-mono text-[11px] tabular-nums">
              <tbody>
                {topEndpoints.length ? (
                  topEndpoints.map((e) => (
                    <tr key={`${e.service}-${e.method}-${e.path}`} className="border-b last:border-0">
                      <td className="py-1 pr-2 font-semibold text-muted-foreground">{e.method}</td>
                      <td className="w-full max-w-0 truncate py-1 pr-2" title={`${e.service} ${e.path}`}>
                        <span className="mr-1.5 uppercase" style={{ color: getServiceColor(e.service) }}>
                          {e.service}
                        </span>
                        {e.path}
                      </td>
                      <td className="py-1 pl-2 text-right whitespace-nowrap text-foreground">{e.count}</td>
                      <td className="py-1 pl-2.5 text-right whitespace-nowrap text-muted-foreground">{fmtMs(e.avg_ms)}</td>
                      <td className="py-1 pl-2.5 text-right whitespace-nowrap">
                        {e.s5 > 0 ? (
                          <span className="text-destructive">{e.s5}×5xx</span>
                        ) : e.s4 > 0 ? (
                          <span className="text-amber-600 dark:text-amber-400">{e.s4}×4xx</span>
                        ) : (
                          <span className="text-muted-foreground/50">0</span>
                        )}
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td className="py-3 text-muted-foreground">No endpoint data</td>
                  </tr>
                )}
              </tbody>
            </table>
          </CardContent>
        </Card>

        <Card className="gap-1.5 py-3 shadow-none">
          <CardHeader className="flex-row items-center justify-between space-y-0 px-3.5 py-0">
            <CardTitle className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
              Slowest Endpoints (p95)
            </CardTitle>
            <span className="font-mono text-[10px] text-muted-foreground">p95 · avg · hits</span>
          </CardHeader>
          <CardContent className="px-3.5">
            <table className="w-full border-collapse font-mono text-[11px] tabular-nums">
              <tbody>
                {slowestEndpoints.length ? (
                  slowestEndpoints.map((e) => (
                    <tr key={`${e.service}-${e.method}-${e.path}`} className="border-b last:border-0">
                      <td className="py-1 pr-2 font-semibold text-muted-foreground">{e.method}</td>
                      <td className="w-full max-w-0 truncate py-1 pr-2" title={`${e.service} ${e.path}`}>
                        <span className="mr-1.5 uppercase" style={{ color: getServiceColor(e.service) }}>
                          {e.service}
                        </span>
                        {e.path}
                      </td>
                      <td className="py-1 pl-2 text-right whitespace-nowrap font-medium text-foreground">
                        {fmtMs(e.p95_ms)}
                      </td>
                      <td className="py-1 pl-2.5 text-right whitespace-nowrap text-muted-foreground">{fmtMs(e.avg_ms)}</td>
                      <td className="py-1 pl-2.5 text-right whitespace-nowrap text-muted-foreground">{e.count}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td className="py-3 text-muted-foreground">No timing data</td>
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
