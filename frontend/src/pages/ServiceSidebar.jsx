import { Layers, ScrollText, Server } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
} from "@/components/ui/sidebar";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/utils/cn";
import { getServiceColor } from "@/utils/format";

function statusDotClass(state) {
  if (state === "running") return "bg-success";
  if (state === "exited" || state === "restarting" || state === "missing") return "bg-destructive";
  return "bg-muted-foreground/50";
}

export function ServiceSidebar({
  title,
  services,
  statusMap,
  selectedSvcs,
  multiMode,
  onToggleMultiMode,
  onSelectService,
}) {
  const isAll = selectedSvcs.includes("all");

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="gap-3 border-b p-3">
        <div className="flex items-center gap-2.5 px-1">
          <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
            <ScrollText className="size-4" />
          </div>
          <div className="grid flex-1 text-left text-sm leading-tight group-data-[collapsible=icon]:hidden">
            <span className="truncate font-semibold">{title || "Docklogs"}</span>
            <span className="truncate text-xs text-muted-foreground tabular-nums">
              {services.length} container{services.length === 1 ? "" : "s"}
            </span>
          </div>
        </div>

        <div className="flex items-center justify-between rounded-md border bg-muted/40 px-2.5 py-1.5 group-data-[collapsible=icon]:hidden">
          <Label htmlFor="multi-svc-switch" className="cursor-pointer text-xs text-muted-foreground">
            Multi-select
          </Label>
          <Switch
            id="multi-svc-switch"
            checked={multiMode}
            onCheckedChange={onToggleMultiMode}
          />
        </div>
      </SidebarHeader>

      <SidebarContent>
        <SidebarGroup className="flex-1 overflow-hidden">
          <SidebarGroupLabel className="flex items-center justify-between">
            <span>Services</span>
            <Badge variant="outline" className="font-mono text-[10px] tabular-nums">
              {services.length}
            </Badge>
          </SidebarGroupLabel>
          <SidebarGroupContent className="h-full">
            <ScrollArea className="h-[calc(100svh-11.5rem)]">
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton
                    isActive={isAll}
                    tooltip="All services"
                    onClick={(e) => onSelectService("all", e)}
                  >
                    <Layers className="size-4 shrink-0" />
                    <span className="font-mono text-xs font-medium">all</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>

                {services.map((id) => {
                  const st = statusMap?.[id];
                  const active = !isAll && selectedSvcs.includes(id);
                  const stateLabel = st?.status || st?.state || "unknown";
                  const svcTheme = getServiceColor(id);
                  return (
                    <SidebarMenuItem key={id}>
                      <SidebarMenuButton
                        isActive={active}
                        tooltip={`${id} (${stateLabel})`}
                        onClick={(e) => onSelectService(id, e)}
                      >
                        <span className={cn("size-2 shrink-0 rounded-full", svcTheme.dot)} />
                        <span className="truncate font-mono text-xs">{id}</span>
                      </SidebarMenuButton>
                      <SidebarMenuBadge>
                        <span
                          title={stateLabel}
                          className={cn("size-2 rounded-full", statusDotClass(st?.state))}
                        />
                      </SidebarMenuBadge>
                    </SidebarMenuItem>
                  );
                })}
              </SidebarMenu>
            </ScrollArea>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarRail />
    </Sidebar>
  );
}

export default ServiceSidebar;
