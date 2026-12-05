import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { ApiError, apiGet } from "./api/client";
import { ToastProvider } from "./components/Toast";
import Home from "./screens/Home";
import Review from "./screens/Review";
import Tracker from "./screens/Tracker";
import ApplicationDetail from "./screens/ApplicationDetail";
import Profiles from "./screens/Profiles";
import ProfileEdit from "./screens/ProfileEdit";
import More from "./screens/More";
import Pacing from "./screens/Pacing";
import AnswerBank from "./screens/AnswerBank";
import WorkdayCompanies from "./screens/WorkdayCompanies";
import { TabBar } from "./components/TabBar";

/** Retry only network errors and 5xx, at most twice; a 4xx will not change on retry. */
export const shouldRetry = (count: number, err: unknown) =>
  !(err instanceof ApiError && err.status < 500) && count < 2;

export const makeQueryClient = () =>
  new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: true, retry: shouldRetry } } });

export const queryClient = makeQueryClient();

export function AppRoutes() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string }>("/api/me"), retry: false });
  if (me.isError) {
    return (
      <div className="splash">
        <div style={{ textAlign: "center" }}>
          <h2>Can't reach the Mac</h2>
          <p>{me.error instanceof Error ? me.error.message : "Unknown error"}</p>
          <button type="button" className="btn pri" onClick={() => me.refetch()}>Retry</button>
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
        <Route path="/profiles" element={<Profiles />} />
        <Route path="/profiles/new" element={<ProfileEdit />} />
        <Route path="/profiles/:id" element={<ProfileEdit />} />
        <Route path="/more" element={<More />} />
        <Route path="/more/pacing" element={<Pacing />} />
        <Route path="/more/answers" element={<AnswerBank />} />
        <Route path="/more/workday" element={<WorkdayCompanies />} />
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
