import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";
import { ApiError, apiGet } from "./api/client";
import { ToastHost } from "./components/ToastHost";
import Home from "./screens/Home";
import Review from "./screens/Review";
import Tracker from "./screens/Tracker";
import JobDetails from "./screens/JobDetails";
import ProfileEdit from "./screens/ProfileEdit";
import ProfileHub from "./screens/ProfileHub";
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

/** `/profiles/:id` (before the Profile hub) → `/profile/search/:id`. */
function OldProfileRedirect() {
  const { id } = useParams();
  return <Navigate replace to={`/profile/search/${id}`} />;
}

/** Job details, remounted per job so one job's answer draft and apply lock never carry to the next. */
function JobDetailsRoute(props: { back: string; backLabel?: string }) {
  const { appId } = useParams();
  return <JobDetails key={appId} {...props} />;
}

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
    <ToastHost>
    <div className="shell">
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/review" element={<Review />} />
        <Route path="/tracker" element={<Tracker />} />
        <Route path="/tracker/:appId" element={<JobDetailsRoute back="/tracker" backLabel="Back to Tracker" />} />
        <Route path="/job/:appId" element={<JobDetailsRoute back="/review" />} />
        <Route path="/profile" element={<ProfileHub />} />
        <Route path="/profile/search/new" element={<ProfileEdit />} />
        <Route path="/profile/search/:id" element={<ProfileEdit />} />
        <Route path="/profile/pacing" element={<Pacing />} />
        <Route path="/profile/answers" element={<AnswerBank />} />
        <Route path="/profile/workday" element={<WorkdayCompanies />} />
        {/* Old routes from before the Profile hub, kept for bookmarks. */}
        <Route path="/more" element={<Navigate replace to="/profile" />} />
        <Route path="/more/pacing" element={<Navigate replace to="/profile/pacing" />} />
        <Route path="/more/answers" element={<Navigate replace to="/profile/answers" />} />
        <Route path="/more/workday" element={<Navigate replace to="/profile/workday" />} />
        <Route path="/profiles" element={<Navigate replace to="/profile" />} />
        <Route path="/profiles/new" element={<Navigate replace to="/profile/search/new" />} />
        <Route path="/profiles/:id" element={<OldProfileRedirect />} />
        <Route path="*" element={<Navigate replace to="/" />} />
      </Routes>
      <TabBar />
    </div>
    </ToastHost>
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
