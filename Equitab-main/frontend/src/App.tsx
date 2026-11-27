import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import Dashboard from "@/pages/Dashboard";
import Instances from "@/pages/Instances";
import InstanceDetail from "@/pages/InstanceDetail";
import Schedule from "@/pages/Schedule";
import Diagnosis from "@/pages/Diagnosis";
import Repairs from "@/pages/Repairs";
import Equity from "@/pages/Equity";
import Experiments from "@/pages/Experiments";
import Analytics from "@/pages/Analytics";
import Settings from "@/pages/Settings";
import NotFound from "@/pages/NotFound";

export default function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/instances" element={<Instances />} />
        <Route path="/instances/:id" element={<InstanceDetail />} />
        <Route path="/schedule" element={<Schedule />} />
        <Route path="/diagnosis" element={<Diagnosis />} />
        <Route path="/repairs" element={<Repairs />} />
        <Route path="/equity" element={<Equity />} />
        <Route path="/experiments" element={<Experiments />} />
        <Route path="/analytics" element={<Analytics />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
