import { useState } from "react";
import { Check, Copy, FileCode2, Search, X } from "lucide-react";
import { toast } from "react-toastify";
import { Button } from "@/components/ui/button";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/States";
import { useServiceFileContent, useServiceFiles } from "@/app/query/useDocklogs";
import { copyToClipboard } from "@/utils/format";
import { cn } from "@/utils/cn";

export function FilesSheet({ service, open, onOpenChange }) {
  const [filter, setFilter] = useState("");
  const [selectedPath, setSelectedPath] = useState("");
  const [copied, setCopied] = useState(false);

  const filesQuery = useServiceFiles(service, open);
  const files = filesQuery.data?.files || [];
  const activePath = selectedPath && files.includes(selectedPath) ? selectedPath : files[0] || "";
  const fileQuery = useServiceFileContent(service, activePath, open);

  const needle = filter.trim().toLowerCase();
  const visibleFiles = needle ? files.filter((f) => f.toLowerCase().includes(needle)) : files;

  const handleCopyFile = async () => {
    const content = fileQuery.data?.content;
    if (!content) return;
    const ok = await copyToClipboard(content);
    if (ok) {
      setCopied(true);
      toast.success("File content copied");
      setTimeout(() => setCopied(false), 1400);
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-4xl">
        <SheetHeader className="border-b px-5 py-4">
          <SheetTitle className="flex items-center gap-2 font-mono text-sm">
            <FileCode2 className="size-4" />
            {service} / files
          </SheetTitle>
          <SheetDescription>Browse repository files for {service} (read-only, up to 200 KB).</SheetDescription>
        </SheetHeader>

        <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[260px_minmax(0,1fr)]">
          <div className="flex flex-col border-b bg-muted/20 md:border-r md:border-b-0">
            <div className="border-b p-3">
              <InputGroup>
                <InputGroupAddon align="inline-start">
                  <Search className="size-3.5 text-muted-foreground" />
                </InputGroupAddon>
                <InputGroupInput
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  placeholder="Find file..."
                  className="h-8 text-xs"
                  aria-label="Filter files"
                />
                {filter && (
                  <InputGroupAddon align="inline-end">
                    <InputGroupButton size="icon-xs" onClick={() => setFilter("")} aria-label="Clear file filter">
                      <X className="size-3" />
                    </InputGroupButton>
                  </InputGroupAddon>
                )}
              </InputGroup>
            </div>
            <ScrollArea className="h-44 flex-1 md:h-auto">
              {filesQuery.isError ? (
                <div className="p-3">
                  <ErrorState message={filesQuery.error?.message} onRetry={filesQuery.refetch} />
                </div>
              ) : filesQuery.isLoading ? (
                <div className="space-y-1.5 p-3">
                  {Array.from({ length: 8 }, (_, i) => (
                    <Skeleton key={i} className="h-6 w-full" />
                  ))}
                </div>
              ) : visibleFiles.length === 0 ? (
                <EmptyState className="border-0 py-8" title="No files found" />
              ) : (
                <div className="space-y-0.5 p-2">
                  {visibleFiles.map((f) => (
                    <button
                      key={f}
                      type="button"
                      onClick={() => setSelectedPath(f)}
                      title={f}
                      className={cn(
                        "block w-full truncate rounded px-2.5 py-1.5 text-left font-mono text-xs transition-colors",
                        f === activePath
                          ? "bg-primary text-primary-foreground font-medium"
                          : "text-muted-foreground hover:bg-accent hover:text-foreground",
                      )}
                    >
                      {f}
                    </button>
                  ))}
                </div>
              )}
            </ScrollArea>
          </div>

          <div className="flex min-h-0 flex-col">
            <div className="flex items-center justify-between gap-2 border-b bg-muted/30 px-4 py-2">
              <span className="truncate font-mono text-xs text-muted-foreground">
                {activePath ? `${service}/${activePath}` : "Select a file"}
              </span>
              <Button
                variant="outline"
                size="sm"
                className="h-7 text-xs"
                disabled={!fileQuery.data?.content}
                onClick={handleCopyFile}
              >
                {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
                {copied ? "Copied" : "Copy file"}
              </Button>
            </div>
            <ScrollArea className="min-h-0 flex-1">
              {fileQuery.isLoading ? (
                <div className="space-y-2 p-4">
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-2/3" />
                </div>
              ) : fileQuery.isError ? (
                <div className="p-4">
                  <ErrorState message={fileQuery.error?.message} onRetry={fileQuery.refetch} />
                </div>
              ) : (
                <pre className="p-4 font-mono text-xs leading-relaxed whitespace-pre">
                  {fileQuery.data?.content || ""}
                </pre>
              )}
            </ScrollArea>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}

export default FilesSheet;
