import { useEffect, useMemo, useRef, useState } from "react";
import { BarChart3, FolderCode, Rocket } from "lucide-react";
import { toast } from "react-toastify";
import { Badge } from "@/components/ui/badge";
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { Spinner } from "@/components/ui/spinner";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { EmptyState, ErrorState, LoadingState } from "@/components/States";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useDocklogsConfig, useLogsQuery, useStatsQuery, useTriggerDeploy } from "@/app/query/useDocklogs";
import { saveBlob } from "@/utils/download";
import { copyToClipboard, formatLogLine } from "@/utils/format";
import { ServiceSidebar } from "./ServiceSidebar";
import { LogToolbar } from "./LogToolbar";
import { LogStream } from "./LogStream";
import { FilesSheet } from "./FilesSheet";
import { StatsPanel } from "./StatsPanel";

function readInitialSelection(allServices) {
  const params = new URLSearchParams(window.location.search);
  const raw = params.get("services") || params.get("service") || localStorage.getItem("logs_svcs") || "all";
  if (raw === "all") return ["all"];
  const valid = raw
    .split(",")
    .map((s) => s.trim())
    .filter((s) => allServices.includes(s));
  return valid.length ? valid : ["all"];
}

export function DocklogsPage() {
  const configQuery = useDocklogsConfig();
  const services = useMemo(() => configQuery.data?.services || [], [configQuery.data]);
  const repoServices = useMemo(() => new Set(configQuery.data?.repo_services || []), [configQuery.data]);
  const title = configQuery.data?.title || "Docklogs";

  const [selectedSvcs, setSelectedSvcs] = useState(null);
  const activeSvcs = useMemo(() => {
    if (!services.length) return ["all"];
    if (!selectedSvcs) return readInitialSelection(services);
    if (selectedSvcs.includes("all")) return ["all"];
    const valid = selectedSvcs.filter((s) => services.includes(s));
    return valid.length ? valid : ["all"];
  }, [selectedSvcs, services]);

  const [multiMode, setMultiMode] = useState(false);
  const [query, setQuery] = useState("");
  const [level, setLevel] = useState("all");
  const [tail, setTail] = useState(250);
  const [reqOnly, setReqOnly] = useState(false);
  const [showTiming, setShowTiming] = useState(() => localStorage.getItem("logs_timing") !== "false");
  const [wrap, setWrap] = useState(() => localStorage.getItem("logs_wrap") !== "false");
  const [live, setLive] = useState(true);
  const [filesOpen, setFilesOpen] = useState(false);
  const [deployConfirmOpen, setDeployConfirmOpen] = useState(false);
  const [statsOpen, setStatsOpen] = useState(() => localStorage.getItem("logs_stats_open") !== "false");
  const [statsRange, setStatsRange] = useState(() => localStorage.getItem("logs_stats_range") || "1h");
  const [statsTail, setStatsTail] = useState(() => Number(localStorage.getItem("logs_stats_tail") || 2000));

  const searchRef = useRef(null);
  const deployMutation = useTriggerDeploy();

  const isAll = activeSvcs.includes("all");
  const singleSvc = !isAll && activeSvcs.length === 1 ? activeSvcs[0] : null;
  const canManageRepo = Boolean(singleSvc && repoServices.has(singleSvc));
  const servicesParam = isAll ? "all" : activeSvcs.join(",");

  const logsQuery = useLogsQuery({
    services: servicesParam,
    tail,
    live,
    enabled: services.length > 0,
  });

  const statsQuery = useStatsQuery({
    services: servicesParam,
    range: statsRange,
    tail: statsTail,
    live,
    enabled: services.length > 0 && statsOpen,
  });

  useEffect(() => {
    document.title = title;
  }, [title]);

  useEffect(() => {
    if (!services.length) return;
    localStorage.setItem("logs_svcs", servicesParam);
    const nextUrl = isAll
      ? window.location.pathname
      : `${window.location.pathname}?services=${encodeURIComponent(servicesParam)}`;
    window.history.replaceState(null, "", nextUrl);
  }, [isAll, servicesParam, services.length]);

  useEffect(() => {
    localStorage.setItem("logs_stats_open", String(statsOpen));
    localStorage.setItem("logs_stats_range", statsRange);
    localStorage.setItem("logs_stats_tail", String(statsTail));
    localStorage.setItem("logs_wrap", String(wrap));
    localStorage.setItem("logs_timing", String(showTiming));
  }, [statsOpen, statsRange, statsTail, wrap, showTiming]);

  useEffect(() => {
    const onKeyDown = (e) => {
      const tag = document.activeElement?.tagName;
      if (e.key === "/" && tag !== "INPUT" && tag !== "TEXTAREA") {
        e.preventDefault();
        searchRef.current?.focus();
      } else if (e.key.toLowerCase() === "s" && !e.ctrlKey && !e.metaKey && !e.altKey && tag !== "INPUT" && tag !== "TEXTAREA") {
        setStatsOpen((v) => !v);
      } else if (e.key === "Escape" && document.activeElement === searchRef.current) {
        setQuery("");
        searchRef.current?.blur();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  const rawLogs = useMemo(() => logsQuery.data?.logs || [], [logsQuery.data]);
  const filteredRows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return rawLogs.filter((e) => {
      if (reqOnly && !e.is_req) return false;
      if (level === "err" && !(e.status >= 500 || /error|exception|traceback/i.test(e.msg))) return false;
      if (level === "warn" && !(e.status >= 400 && e.status < 500)) return false;
      if (level === "ok" && !(e.status >= 200 && e.status < 300)) return false;
      if (level === "slow" && !(e.ms != null && e.ms >= 500)) return false;
      if (needle && !(e.msg.toLowerCase().includes(needle) || e.service.toLowerCase().includes(needle))) return false;
      return true;
    });
  }, [rawLogs, query, reqOnly, level]);

  const metaParts = useMemo(() => {
    if (logsQuery.isError) return "offline";
    const parts = [`${filteredRows.length} lines`];
    const errCount = filteredRows.filter((e) => e.status >= 500).length;
    if (errCount) parts.push(`${errCount} errors`);
    if (showTiming) {
      const timed = filteredRows.map((e) => e.ms).filter((v) => v != null);
      if (timed.length) {
        const avg = Math.round(timed.reduce((a, b) => a + b, 0) / timed.length);
        parts.push(`avg ${avg}ms`);
      }
    }
    return parts.join(" · ");
  }, [filteredRows, showTiming, logsQuery.isError]);

  const handleSelectService = (id, event) => {
    if (id === "all") {
      setSelectedSvcs(["all"]);
      setMultiMode(false);
      setFilesOpen(false);
      return;
    }
    if (multiMode || event?.ctrlKey || event?.metaKey) {
      setMultiMode(true);
      const current = activeSvcs.filter((s) => s !== "all");
      const next = current.includes(id) ? current.filter((s) => s !== id) : [...current, id];
      if (!next.length) {
        setSelectedSvcs(["all"]);
        setMultiMode(false);
      } else {
        setSelectedSvcs(next);
      }
      if (next.length !== 1) setFilesOpen(false);
      return;
    }
    setSelectedSvcs([id]);
  };

  const handleToggleMultiMode = (checked) => {
    setMultiMode(checked);
    if (!checked && activeSvcs.length > 1) {
      setSelectedSvcs([activeSvcs[0]]);
    }
  };

  const handleCopyLogs = async () => {
    const text = filteredRows.map(formatLogLine).join("\n");
    const ok = await copyToClipboard(text);
    if (ok) toast.success(`Copied ${filteredRows.length} log line(s)`);
  };

  const handleDownloadLogs = () => {
    const text = filteredRows.map(formatLogLine).join("\n");
    if (!text) return;
    const name = `${isAll ? "all" : activeSvcs.join("-")}-logs.log`;
    saveBlob(new Blob([text], { type: "text/plain;charset=utf-8" }), name);
  };

  if (configQuery.isLoading) {
    return (
      <div className="flex min-h-svh items-center justify-center bg-background">
        <LoadingState label="Connecting to log stream..." />
      </div>
    );
  }

  if (configQuery.isError) {
    return (
      <div className="mx-auto flex min-h-svh max-w-lg items-center p-6">
        <ErrorState title="Could not load log configuration" message={configQuery.error?.message} onRetry={configQuery.refetch} />
      </div>
    );
  }

  if (!services.length) {
    return (
      <div className="mx-auto flex min-h-svh max-w-lg items-center p-6">
        <EmptyState
          title="No log access"
          description="Your account does not have permission to view any service logs."
          action={
            <Button variant="outline" size="sm" asChild>
              <a href="/portal">Back to portal</a>
            </Button>
          }
        />
      </div>
    );
  }

  const deployInfo = logsQuery.data?.deploy;
  const deployRunning = Boolean(deployInfo?.running);
  const deployStatusText = deployInfo?.status && deployInfo.status !== "idle" ? deployInfo.status : "";
  const selectionLabel = isAll ? "ALL" : activeSvcs.map((s) => s.toUpperCase()).join(" + ");

  const statsLastUpdated = statsQuery.dataUpdatedAt
    ? new Date(statsQuery.dataUpdatedAt).toLocaleTimeString("en-GB", { hour12: false })
    : "";

  const handleFilterService = (serviceId) => {
    setSelectedSvcs([serviceId]);
    setMultiMode(false);
    toast.info(`Filtered logs to ${serviceId.toUpperCase()}`);
  };

  const handleFilterEndpoint = (serviceId, path) => {
    const needle = path.split(":id")[0].replace(/\/$/, "");
    setSelectedSvcs([serviceId]);
    setMultiMode(false);
    setReqOnly(true);
    setLevel("all");
    setQuery(needle);
    toast.info(`Filtered to ${serviceId.toUpperCase()} ${needle}`);
  };

  const handleFilterLevel = (nextLevel) => {
    setReqOnly(true);
    setLevel(nextLevel);
    const label = nextLevel === "err" ? "5xx errors" : nextLevel === "warn" ? "4xx warnings" : "2xx OK";
    toast.info(`Showing ${label}`);
  };

  return (
    <SidebarProvider defaultOpen={!document.cookie.includes("sidebar_state=false")}>
      <ServiceSidebar
        title={title}
        services={services}
        statusMap={logsQuery.data?.status}
        selectedSvcs={activeSvcs}
        multiMode={multiMode}
        onToggleMultiMode={handleToggleMultiMode}
        onSelectService={handleSelectService}
      />

      <SidebarInset>
        <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-2 border-b bg-background/80 px-4 backdrop-blur">
          <SidebarTrigger className="-ml-1" />
          <Separator orientation="vertical" className="mr-1 h-4" />
          <Breadcrumb>
            <BreadcrumbList>
              <BreadcrumbItem className="text-xs">Logs</BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbPage className="font-mono text-xs">{selectionLabel}</BreadcrumbPage>
              </BreadcrumbItem>
            </BreadcrumbList>
          </Breadcrumb>

          {deployStatusText && (
            <Tooltip>
              <TooltipTrigger asChild>
                <Badge variant="secondary" className="ml-2 gap-1.5 font-mono text-[11px]">
                  {deployRunning && <Spinner className="size-3" />}
                  {deployStatusText}
                </Badge>
              </TooltipTrigger>
              {deployInfo?.output && (
                <TooltipContent className="max-w-md font-mono text-xs whitespace-pre-wrap">
                  {deployInfo.output}
                </TooltipContent>
              )}
            </Tooltip>
          )}

          <div className="ml-auto flex items-center gap-1.5">
            <Button
              variant={statsOpen ? "secondary" : "outline"}
              size="sm"
              className="h-8"
              onClick={() => setStatsOpen((v) => !v)}
            >
              <BarChart3 className="size-3.5" />
              Stats
            </Button>
            {canManageRepo && (
              <>
                <Button variant="outline" size="sm" className="h-8" onClick={() => setFilesOpen(true)}>
                  <FolderCode className="size-3.5" />
                  Files
                </Button>
                <Button
                  size="sm"
                  className="h-8"
                  disabled={deployRunning || deployMutation.isPending}
                  onClick={() => setDeployConfirmOpen(true)}
                >
                  {deployRunning || deployMutation.isPending ? <Spinner /> : <Rocket className="size-3.5" />}
                  Deploy {singleSvc}
                </Button>
              </>
            )}
            <Separator orientation="vertical" className="mx-1 hidden h-4 md:block" />
            <div className="hidden items-center gap-1 md:flex">
              <Button variant="ghost" size="sm" className="h-8" asChild>
                <a href="/portal">Portal</a>
              </Button>
              <Button variant="ghost" size="sm" className="h-8" asChild>
                <a href="/admin/db/">DB</a>
              </Button>
              <Button variant="ghost" size="sm" className="h-8" asChild>
                <a href="/admin">Admin</a>
              </Button>
            </div>
            <ThemeToggle />
          </div>
        </header>

        <main className="@container/content flex flex-1 flex-col gap-3 p-4 lg:p-5">
          {statsOpen && (
            <StatsPanel
              data={statsQuery.data}
              isLoading={statsQuery.isLoading}
              isFetching={statsQuery.isFetching}
              range={statsRange}
              onRangeChange={setStatsRange}
              tail={statsTail}
              onTailChange={setStatsTail}
              onRefresh={() => statsQuery.refetch()}
              onClose={() => setStatsOpen(false)}
              onFilterService={handleFilterService}
              onFilterEndpoint={handleFilterEndpoint}
              onFilterLevel={handleFilterLevel}
              selectionLabel={selectionLabel}
              lastUpdated={statsLastUpdated}
            />
          )}

          <LogToolbar
            searchRef={searchRef}
            query={query}
            onQueryChange={setQuery}
            level={level}
            onLevelChange={setLevel}
            tail={tail}
            onTailChange={setTail}
            reqOnly={reqOnly}
            onReqOnlyChange={setReqOnly}
            showTiming={showTiming}
            onShowTimingChange={setShowTiming}
            wrap={wrap}
            onWrapChange={setWrap}
            live={live}
            onLiveChange={setLive}
            isFetching={logsQuery.isFetching}
            onRefresh={() => logsQuery.refetch()}
            onCopyLogs={handleCopyLogs}
            onDownloadLogs={handleDownloadLogs}
            hasRows={filteredRows.length > 0}
            metaParts={metaParts}
          />

          <LogStream
            rows={filteredRows}
            showTiming={showTiming}
            wrap={wrap}
            isLoading={logsQuery.isLoading}
            isError={logsQuery.isError}
            error={logsQuery.error}
            hasActiveFilters={Boolean(query.trim() || level !== "all" || reqOnly)}
            onClearFilters={() => {
              setQuery("");
              setLevel("all");
              setReqOnly(false);
            }}
            onRetry={() => logsQuery.refetch()}
          />
        </main>
      </SidebarInset>

      {canManageRepo && (
        <FilesSheet service={singleSvc} open={filesOpen} onOpenChange={setFilesOpen} />
      )}

      <ConfirmDialog
        open={deployConfirmOpen}
        onOpenChange={setDeployConfirmOpen}
        title={`Pull & deploy "${singleSvc ?? ""}"?`}
        description="This will run git fetch + reset --hard origin/main and rebuild/restart the container via docker compose."
        confirmLabel="Pull & deploy"
        destructive={false}
        loading={deployMutation.isPending}
        onConfirm={async () => {
          if (singleSvc) await deployMutation.mutateAsync(singleSvc);
        }}
      />
    </SidebarProvider>
  );
}

export default DocklogsPage;
