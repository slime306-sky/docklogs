import axios from "axios";
import { toast } from "react-toastify";

export const getApiBase = () => window.location.pathname.replace(/\/$/, "");

const axiosClient = axios.create({
  timeout: 20000,
  withCredentials: true,
  headers: { Accept: "application/json" },
});

axiosClient.interceptors.request.use((config) => {
  if (!config.baseURL) config.baseURL = getApiBase();
  return config;
});

axiosClient.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const config = error.config ?? {};
    const status = error.response?.status;
    const message = error.response?.data?.error || error.response?.data?.detail || error.message || "Request failed";
    if (!config.skipErrorToast) {
      toast.error(message, { toastId: `${status}-${message}` });
    }
    return Promise.reject({ status, message, data: error.response?.data });
  },
);

export default axiosClient;
