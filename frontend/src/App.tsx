import React, { lazy, Suspense, useEffect, useState } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { Sidebar } from './components/layout/Sidebar';
import { TopBar } from './components/layout/TopBar';
import { LoginPage } from './pages/LoginPage';
import { AuthProvider } from './context/AuthContext';
import { AuthGuard } from './components/common/AuthGuard';
import { healthApi } from './services/api';
import './App.css';

// Each page is downloaded on first visit, keeping the initial bundle small.
const DashboardPage = lazy(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));
const OrdersPage = lazy(() => import('./pages/OrdersPage').then((m) => ({ default: m.OrdersPage })));
const ShipmentsPage = lazy(() => import('./pages/ShipmentsPage').then((m) => ({ default: m.ShipmentsPage })));
const ProcurementPage = lazy(() => import('./pages/ProcurementPage').then((m) => ({ default: m.ProcurementPage })));
const InventoryPage = lazy(() => import('./pages/InventoryPage').then((m) => ({ default: m.InventoryPage })));
const ControlTowerPage = lazy(() => import('./pages/ControlTowerPage').then((m) => ({ default: m.ControlTowerPage })));
const AgentsPage = lazy(() => import('./pages/AgentsPage').then((m) => ({ default: m.AgentsPage })));
const ReportsPage = lazy(() => import('./pages/ReportsPage').then((m) => ({ default: m.ReportsPage })));
const WorkflowVisualizerPage = lazy(() => import('./pages/WorkflowVisualizerPage').then((m) => ({ default: m.WorkflowVisualizerPage })));

const MainLayout: React.FC<{ systemOnline: boolean }> = ({ systemOnline }) => {
  return (
    <div className="layout">
      <Sidebar />
      <div className="main-content">
        <TopBar isHealthy={systemOnline} />
        <main>
          <Suspense fallback={<div role="status" style={{ padding: '2rem' }}>Loading...</div>}>
          <Routes>
            <Route path="/"              element={<DashboardPage />} />
            <Route path="/orders"        element={<OrdersPage />} />
            <Route path="/shipments"     element={<ShipmentsPage />} />
            <Route path="/procurement"   element={<ProcurementPage />} />
            <Route path="/inventory"     element={<InventoryPage />} />
            <Route path="/control-tower" element={<ControlTowerPage />} />
            <Route path="/events"        element={<Navigate to="/control-tower" replace />} />
            <Route path="/simulate"      element={<Navigate to="/control-tower" replace />} />
            <Route path="/workflows"     element={<WorkflowVisualizerPage />} />
            <Route path="/workflow"      element={<WorkflowVisualizerPage />} />
            <Route path="/visualizer"    element={<WorkflowVisualizerPage />} />
            <Route path="/agents"        element={<AgentsPage />} />
            <Route path="/reports"       element={<ReportsPage />} />
          </Routes>
          </Suspense>
        </main>
      </div>
    </div>
  );
};

const App: React.FC = () => {
  const [systemOnline, setSystemOnline] = useState(false);

  useEffect(() => {
    const check = async () => {
      const h = await healthApi.check();
      setSystemOnline(h.status === 'ok');
    };
    check();
    const interval = setInterval(check, 10_000);
    return () => clearInterval(interval);
  }, []);

  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/*"
            element={
              <AuthGuard>
                <MainLayout systemOnline={systemOnline} />
              </AuthGuard>
            }
          />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
};

export default App;
