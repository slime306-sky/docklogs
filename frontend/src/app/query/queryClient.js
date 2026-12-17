import { QueryClient } from "@tanstack/react-query";

const shouldRetry = (failureCount, error) => {
  const status = error?.status;
  if (status && status >= 400 && status < 500) return false;
  return failureCount < 1;
};

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 2_000, retry: shouldRetry, refetchOnWindowFocus: false },
    mutations: { retry: false },
  },
});
