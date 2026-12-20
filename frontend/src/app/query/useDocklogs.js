import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "react-toastify";
import { getConfig, getLogs, getServiceFile, getServiceFiles, getStats, triggerDeploy } from "../apis";

export const docklogsKeys = {
  config: ["docklogs", "config"],
  logs: (services, tail) => ["docklogs", "logs", services, tail],
  stats: (services, range, tail) => ["docklogs", "stats", services, range, tail],
  files: (service) => ["docklogs", "files", service],
  file: (service, path) => ["docklogs", "file", service, path],
};

export const useDocklogsConfig = () =>
  useQuery({
    queryKey: docklogsKeys.config,
    queryFn: getConfig,
    staleTime: 60_000,
  });

export const useLogsQuery = ({ services, tail, live, enabled }) =>
  useQuery({
    queryKey: docklogsKeys.logs(services, tail),
    queryFn: () => getLogs({ services, tail }),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: () => {
      if (!live || document.hidden) return false;
      const sel = window.getSelection();
      if (sel && sel.toString().length > 0) return false;
      return 3000;
    },
  });

export const useStatsQuery = ({ services, range, tail, live, enabled }) =>
  useQuery({
    queryKey: docklogsKeys.stats(services, range, tail),
    queryFn: () => getStats({ services, range, tail }),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: () => (!live || document.hidden ? false : 5000),
  });

export const useServiceFiles = (service, open) =>
  useQuery({
    queryKey: docklogsKeys.files(service),
    queryFn: () => getServiceFiles(service),
    enabled: Boolean(open && service),
    staleTime: 15_000,
  });

export const useServiceFileContent = (service, path, open) =>
  useQuery({
    queryKey: docklogsKeys.file(service, path),
    queryFn: () => getServiceFile({ service, path }),
    enabled: Boolean(open && service && path),
    staleTime: 15_000,
  });

export const useTriggerDeploy = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: triggerDeploy,
    onSuccess: (data) => {
      toast.success(`Deploy started for ${data?.started || "service"}`);
      qc.invalidateQueries({ queryKey: ["docklogs", "logs"] });
    },
  });
};
