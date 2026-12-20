import axiosClient from "./axiosClient";

export const getConfig = () => axiosClient.get("/api/config");

export const getLogs = ({ services, tail }) =>
  axiosClient.get("/api/logs", {
    params: { services, tail },
    skipErrorToast: true,
  });

export const getStats = ({ services, tail }) =>
  axiosClient.get("/api/stats", {
    params: { services, tail },
    skipErrorToast: true,
  });

export const getServiceFiles = (service) =>
  axiosClient.get("/api/files", { params: { service } });

export const getServiceFile = ({ service, path }) =>
  axiosClient.get("/api/file", { params: { service, path } });

export const triggerDeploy = (service) =>
  axiosClient.post("/api/deploy", null, { params: { service } });
