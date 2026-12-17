import { BrowserRouter, Link, Route, Routes } from 'react-router-dom';
import type { ReactNode } from 'react';
import { AppProvider, readRuntimeConfig, type RuntimeConfig } from './app/context';
import { ErrorBoundary } from './app/ErrorBoundary';
import { AppShell } from './components/layout/AppShell';
import { Card, CardHead } from './components/ui/Card';
import { PageHeader } from './components/ui/PageHeader';
import { ToastProvider } from './components/ui/Toast';
import { DataPage } from './pages/DataPage';
import { EvalPage } from './pages/EvalPage';
import { ModelsPage } from './pages/ModelsPage';
import { OpsPage } from './pages/OpsPage';
import { OverviewPage } from './pages/OverviewPage';
import { PlaygroundPage } from './pages/PlaygroundPage';
import { ReportsPage } from './pages/ReportsPage';
import { TrainPage } from './pages/TrainPage';
import { WizardPage } from './pages/WizardPage';

export function NotFoundPage() {
  return (
    <>
      <PageHeader eyebrow="404" title="页面不存在" sub="检查地址，或从导航返回已存在的页面。" />
      <Card>
        <CardHead title="没有找到这个页面" />
        <div className="ds-row">
          <Link className="ds-btn" data-variant="primary" to="/">
            回到概览
          </Link>
          <Link className="ds-btn" data-variant="secondary" to="/wizard">
            打开设置向导
          </Link>
        </div>
      </Card>
    </>
  );
}

/** Route table shared by the browser app and the embed library. */
export function StudioRoutes() {
  return (
    <Routes>
      <Route path="/" element={<AppShell />}>
        <Route index element={<OverviewPage />} />
        <Route path="wizard" element={<WizardPage />} />
        <Route path="data" element={<DataPage />} />
        <Route path="train" element={<TrainPage />} />
        <Route path="eval" element={<EvalPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="models" element={<ModelsPage />} />
        <Route path="playground" element={<PlaygroundPage />} />
        <Route path="ops" element={<OpsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

/** Providers and error boundary without a router; the host supplies history. */
export function StudioApp({ config, children }: { config: RuntimeConfig; children?: ReactNode }) {
  return (
    <ErrorBoundary>
      <AppProvider config={config}>
        <ToastProvider>{children}</ToastProvider>
      </AppProvider>
    </ErrorBoundary>
  );
}

/** Browser entry: reads runtime config from the host page. */
export function App({ config = readRuntimeConfig() }: { config?: RuntimeConfig }) {
  return (
    <StudioApp config={config}>
      <BrowserRouterImpl />
    </StudioApp>
  );
}

function BrowserRouterImpl() {
  return (
    <BrowserRouter>
      <StudioRoutes />
    </BrowserRouter>
  );
}
