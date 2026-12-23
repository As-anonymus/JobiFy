import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { ApiError, apiGet } from "./api/client";
import { useMachine } from "./api/machine";
import { ToastHost } from "./components/ToastHost";
import { ChatWidget } from "./components/ChatWidget";
import Home from "./screens/Home";
import Setup from "./screens/Setup";
import SignIn from "./screens/SignIn";
import Analytics from "./screens/Analytics";
import Help from "./screens/Help";
import Review from "./screens/Review";
import Tracker from "./screens/Tracker";
import JobDetails from "./screens/JobDetails";
import ProfileEdit from "./screens/ProfileEdit";
import ProfileHub from "./screens/ProfileHub";
import Pacing from "./screens/Pacing";
import AnswerBank from "./screens/AnswerBank";
import ResumeVersions from "./screens/ResumeVersions";
import ResumeCheck from "./screens/ResumeCheck";
import MailTracker from "./screens/MailTracker";
import Takeover from "./screens/Takeover";
import WorkHistory from "./screens/WorkHistory";
import WorkdayCompanies from "./screens/WorkdayCompanies";
import GreenhouseCompanies from "./screens/GreenhouseCompanies";
import CompanyPage from "./screens/CompanyPage";
import { TabBar } from "./components/TabBar";
import { TopBar } from "./components/TopBar";
import { Sidebar } from "./components/Sidebar";
import { useMedia } from "./components/nav";
import { Skeleton } from "./components/Skeleton";
import { ErrorState } from "./components/ErrorState";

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

/** The live view, remounted per application so one session's socket and state never carry to the next. */
function TakeoverRoute() {
  const { appId } = useParams();
  return <Takeover key={appId} />;
}

/** The sign-in page stands outside the app: nothing in it needs the owner to be signed in. */
export function AppRoutes() {
  return useLocation().pathname === "/sign-in" ? <SignIn /> : <SignedIn />;
}

function SignedIn() {
  const wide = useMedia("(min-width: 900px)");
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string }>("/api/me"), retry: false });
  const machine = useMachine();
  if (me.isError) {
    return (
      <div className="splash">
        <ErrorState title={`Can't reach the ${machine}`} message={me.error instanceof Error ? me.error.message : "Unknown error"} onRetry={() => me.refetch()} />
      </div>
    );
  }
  if (!me.data) return <div className="splash"><Skeleton /></div>;
  return (
    <ToastHost>
    <div className="shell">
      {wide && <Sidebar />}
      {!wide && <TopBar />}
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/setup" element={<Setup />} />
        <Route path="/review" element={<Review />} />
        <Route path="/tracker" element={<Tracker />} />
        <Route path="/tracker/mail" element={<MailTracker />} />
        <Route path="/tracker/:appId" element={<JobDetailsRoute back="/tracker" backLabel="Back to Tracker" />} />
        <Route path="/job/:appId" element={<JobDetailsRoute back="/review" />} />
        <Route path="/takeover/:appId" element={<TakeoverRoute />} />
        <Route path="/analytics" element={<Analytics />} />
        <Route path="/resume" element={<ResumeCheck />} />
        <Route path="/company/:key" element={<CompanyPage />} />
        <Route path="/help" element={<Help />} />
        <Route path="/profile" element={<ProfileHub />} />
        <Route path="/profile/search/new" element={<ProfileEdit />} />
        <Route path="/profile/search/:id" element={<ProfileEdit />} />
        <Route path="/profile/pacing" element={<Pacing />} />
        <Route path="/profile/answers" element={<AnswerBank />} />
        <Route path="/profile/resume" element={<ResumeVersions />} />
        <Route path="/profile/history" element={<WorkHistory />} />
        <Route path="/profile/workday" element={<WorkdayCompanies />} />
        <Route path="/profile/greenhouse" element={<GreenhouseCompanies />} />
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
      {!wide && <TabBar />}
      <ChatWidget />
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
