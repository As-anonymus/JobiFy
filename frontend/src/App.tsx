import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { ApiError, apiGet } from "./api/client";
import { ToastProvider } from "./components/Toast";
import Home from "./screens/Home";
import Review from "./screens/Review";
import Tracker from "./screens/Tracker";
import ApplicationDetail from "./screens/ApplicationDetail";
import { TabBar } from "./components/TabBar";

/** Never retry a 401 (the client already redirected to login); cap other retries at 2. */
export const shouldRetry = (count: number, err: unknown) =>
  !(err instanceof ApiError && err.status === 401) && count < 2;

export const makeQueryClient = () =>
  new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: true, retry: shouldRetry } } });

export const queryClient = makeQueryClient();

const Placeholder = ({ text }: { text: string }) => (
  <div className="screen">
    <p className="muted">{text}</p>
  </div>
);

export function AppRoutes() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string }>("/api/me"), retry: false });
  if (me.isError) {
    return (
      <div className="splash">
        <div style={{ textAlign: "center" }}>
          <h2>Can't reach the Mac</h2>
          <p>{me.error instanceof Error ? me.error.message : "Unknown error"}</p>
          <button onClick={() => me.refetch()}>Retry</button>
        </div>
      </div>
    );
  }
  if (!me.data) return <div className="splash">Loading…</div>;
  return (
    <ToastProvider>
    <div className="shell">
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/review" element={<Review />} />
        <Route path="/tracker" element={<Tracker />} />
        <Route path="/tracker/:id" element={<ApplicationDetail />} />
        <Route path="/profiles" element={<Placeholder text="Profiles go here." />} />
        <Route path="/more" element={<Placeholder text="Settings go here." />} />
      </Routes>
      <TabBar />
    </div>
    </ToastProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <QueryClientProvider client={queryClient}>
        <AppRoutes />
      </QueryClientProvider>
    </BrowserRouter>
  );
}
