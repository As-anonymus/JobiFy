import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { apiGet } from "./api/client";
import { TabBar } from "./components/TabBar";

export const queryClient = new QueryClient({
  defaultOptions: { queries: { refetchOnWindowFocus: true } },
});

const Placeholder = ({ text }: { text: string }) => (
  <div className="screen">
    <p className="muted">{text}</p>
  </div>
);

export function AppRoutes() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string }>("/api/me"), retry: false });
  if (!me.data) return <div className="splash">{me.isError ? "" : "Loading…"}</div>;
  return (
    <div className="shell">
      <Routes>
        <Route path="/" element={<Placeholder text="Dashboard goes here." />} />
        <Route path="/review" element={<Placeholder text="Review queue goes here." />} />
        <Route path="/tracker" element={<Placeholder text="Tracker goes here." />} />
        <Route path="/profiles" element={<Placeholder text="Profiles go here." />} />
        <Route path="/more" element={<Placeholder text="Settings go here." />} />
      </Routes>
      <TabBar />
    </div>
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
