import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import Layout from "./components/Layout";
import { Loading } from "./components/ui";
import { useAuth } from "./lib/auth";
import Login from "./pages/Login";

const Dashboard = lazy(() => import("./pages/Dashboard"));
const ChartPage = lazy(() => import("./pages/ChartPage"));
const ActiveSignals = lazy(() => import("./pages/ActiveSignals"));
const SignalHistory = lazy(() => import("./pages/SignalHistory"));
const SignalDetails = lazy(() => import("./pages/SignalDetails"));
const Analysis = lazy(() => import("./pages/Analysis"));
const News = lazy(() => import("./pages/News"));
const Calendar = lazy(() => import("./pages/Calendar"));
const Sentiment = lazy(() => import("./pages/Sentiment"));
const Sessions = lazy(() => import("./pages/Sessions"));
const Performance = lazy(() => import("./pages/Performance"));
const RiskCalculator = lazy(() => import("./pages/RiskCalculator"));
const Backtests = lazy(() => import("./pages/Backtests"));
const Models = lazy(() => import("./pages/Models"));
const Reports = lazy(() => import("./pages/Reports"));
const SystemHealth = lazy(() => import("./pages/SystemHealth"));
const Providers = lazy(() => import("./pages/Providers"));
const SettingsPage = lazy(() => import("./pages/Settings"));
const Admin = lazy(() => import("./pages/Admin"));
const Paper = lazy(() => import("./pages/Paper"));

function Protected({ children, admin }: { children: ReactNode; admin?: boolean }) {
  const { me, loading } = useAuth();
  if (loading) return <Loading />;
  if (!me) return <Navigate to="/login" replace />;
  if (admin && me.role !== "admin") return <Navigate to="/" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route element={<Protected><Layout /></Protected>}>
            <Route index element={<Dashboard />} />
            <Route path="chart" element={<ChartPage />} />
            <Route path="signals" element={<SignalHistory />} />
            <Route path="signals/active" element={<ActiveSignals />} />
            <Route path="signals/:id" element={<SignalDetails />} />
            <Route path="analysis" element={<Analysis />} />
            <Route path="news" element={<News />} />
            <Route path="calendar" element={<Calendar />} />
            <Route path="sentiment" element={<Sentiment />} />
            <Route path="sessions" element={<Sessions />} />
            <Route path="performance" element={<Performance />} />
            <Route path="risk" element={<RiskCalculator />} />
            <Route path="backtests" element={<Backtests />} />
            <Route path="models" element={<Models />} />
            <Route path="reports" element={<Reports />} />
            <Route path="system" element={<SystemHealth />} />
            <Route path="providers" element={<Providers />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="paper" element={<Paper />} />
            <Route path="admin" element={<Protected admin><Admin /></Protected>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
}
