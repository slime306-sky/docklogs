import { Copy, Download, RefreshCw, Search, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group";
import { Kbd } from "@/components/ui/kbd";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

const LEVEL_OPTIONS = [
  { value: "all", label: "All" },
  { value: "err", label: "Errors" },
  { value: "warn", label: "4xx" },
  { value: "ok", label: "2xx" },
  { value: "slow", label: "Slow >500ms" },
];

export function LogToolbar({
  searchRef,
  query,
  onQueryChange,
  level,
  onLevelChange,
  tail,
  onTailChange,
  reqOnly,
  onReqOnlyChange,
  showTiming,
  onShowTimingChange,
  wrap,
  onWrapChange,
  live,
  onLiveChange,
  isFetching,
  onRefresh,
  onCopyLogs,
  onDownloadLogs,
  hasRows,
  metaParts,
}) {
  return (
    <div className="flex flex-wrap items-center gap-2.5 rounded-lg border bg-card p-3">
      <div className="w-56 sm:w-64">
        <InputGroup>
          <InputGroupAddon align="inline-start">
            <Search className="size-3.5 text-muted-foreground" />
          </InputGroupAddon>
          <InputGroupInput
            ref={searchRef}
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
            placeholder="Filter logs..."
            className="h-8 text-xs"
            aria-label="Filter logs"
          />
          <InputGroupAddon align="inline-end">
            {query ? (
              <InputGroupButton size="icon-xs" onClick={() => onQueryChange("")} aria-label="Clear filter">
                <X className="size-3" />
              </InputGroupButton>
            ) : (
              <Kbd>/</Kbd>
            )}
          </InputGroupAddon>
        </InputGroup>
      </div>

      <ToggleGroup
        type="single"
        value={level}
        onValueChange={(v) => v && onLevelChange(v)}
        className="flex flex-wrap gap-1"
      >
        {LEVEL_OPTIONS.map((opt) => (
          <ToggleGroupItem
            key={opt.value}
            value={opt.value}
            variant="outline"
            size="sm"
            className="h-8 px-2.5 text-xs data-[state=on]:bg-primary data-[state=on]:text-primary-foreground"
          >
            {opt.label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>

      <Select value={String(tail)} onValueChange={(v) => onTailChange(Number(v))}>
        <SelectTrigger className="h-8 w-28 text-xs" aria-label="Lines to fetch">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {[100, 250, 500, 1000].map((n) => (
            <SelectItem key={n} value={String(n)}>
              {n} lines
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <div className="flex flex-wrap items-center gap-3 px-1">
        <div className="flex items-center gap-1.5">
          <Switch id="req-only" checked={reqOnly} onCheckedChange={onReqOnlyChange} />
          <Label htmlFor="req-only" className="cursor-pointer text-xs text-muted-foreground">
            Requests
          </Label>
        </div>
        <div className="flex items-center gap-1.5">
          <Switch id="show-speed" checked={showTiming} onCheckedChange={onShowTimingChange} />
          <Label htmlFor="show-speed" className="cursor-pointer text-xs text-muted-foreground">
            Speed
          </Label>
        </div>
        <div className="flex items-center gap-1.5">
          <Switch id="wrap-lines" checked={wrap} onCheckedChange={onWrapChange} />
          <Label htmlFor="wrap-lines" className="cursor-pointer text-xs text-muted-foreground">
            Wrap
          </Label>
        </div>
        <div className="flex items-center gap-1.5">
          <Switch id="live-poll" checked={live} onCheckedChange={onLiveChange} />
          <Label htmlFor="live-poll" className="cursor-pointer text-xs text-muted-foreground">
            Live
          </Label>
        </div>
      </div>

      <div className="ml-auto flex flex-wrap items-center gap-2">
        <Badge variant="outline" className="font-mono text-xs tabular-nums">
          {metaParts}
        </Badge>
        <Button variant="outline" size="sm" className="h-8" onClick={onRefresh} disabled={isFetching}>
          {isFetching ? <Spinner /> : <RefreshCw className="size-3.5" />}
          Refresh
        </Button>
        <Button variant="outline" size="sm" className="h-8" disabled={!hasRows} onClick={onCopyLogs}>
          <Copy className="size-3.5" />
          Copy
        </Button>
        <Button variant="outline" size="sm" className="h-8" disabled={!hasRows} onClick={onDownloadLogs}>
          <Download className="size-3.5" />
          Save .log
        </Button>
      </div>
    </div>
  );
}

export default LogToolbar;
