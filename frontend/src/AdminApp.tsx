import { lazy, useEffect, type ReactNode } from 'react';
import { BrowserRouter, Navigate, Routes, Route, useLocation, useParams } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider } from './contexts/AuthContext';
import { useAuth } from './hooks/useAuth';
import { ThemeProvider } from './contexts/ThemeContext';
import { ToastProvider } from './contexts/ToastContext';
import { ErrorBoundary } from './components/ErrorBoundary';
import AuthLayout from './components/AuthLayout';
import { NotFoundPage } from './app/guards';
import { InstallationLayout } from './pages/installation/InstallationLayout';
import OverviewPage from './pages/installation/OverviewPage';

const ActivityPage = lazy(() => import('./pages/installation/ActivityPage'));
const EmailActivityPage = lazy(() => import('./pages/installation/EmailActivityPage'));
const ErrorsPage = lazy(() => import('./pages/installation/ErrorsPage'));
const GuideInstructionsPage = lazy(() => import('./pages/installation/GuideInstructionsPage'));
const GuideUsagePage = lazy(() => import('./pages/installation/GuideUsagePage'));
const ImportPeoplePage = lazy(() => import('./pages/installation/ImportPeoplePage'));
const NewOrganizationPage = lazy(() => import('./pages/installation/NewOrganizationPage'));
const OrganizationActivityPage = lazy(() => import('./pages/installation/OrganizationActivityPage'));
const OrganizationAppsPage = lazy(() => import('./pages/installation/OrganizationAppsPage'));
const OrganizationDetailsPage = lazy(() => import('./pages/installation/OrganizationDetailsPage'));
const OrganizationPeoplePage = lazy(() => import('./pages/installation/OrganizationPeoplePage'));
const OrganizationsPage = lazy(() => import('./pages/installation/OrganizationsPage'));
const PermissionsPage = lazy(() => import('./pages/installation/PermissionsPage'));
const ServerPage = lazy(() => import('./pages/installation/ServerPage'));
const SetupJobPage = lazy(() => import('./pages/installation/SetupJobPage'));
const SetupJobsPage = lazy(() => import('./pages/installation/SetupJobsPage'));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

/** Take away the loader admin.html shows until there's something to look at. */
function hideInitialLoader() {
  const loader = document.getElementById('initial-loader');
  if (loader) {
    loader.classList.add('fade-out');
    setTimeout(() => loader.remove(), 300);
  }
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const { isAuthenticated, isLoading, isPlatformAdmin } = useAuth();
  const { pathname, search, hash } = useLocation();

  useEffect(() => {
    if (!isLoading) hideInitialLoader();
  }, [isLoading]);

  useEffect(() => {
    if (isLoading || isAuthenticated) return;
    // Sign-in is the main app's, on the same address. `redirect` is a path,
    // which SignInPage checks before following.
    const here = `/admin${pathname === '/' ? '' : pathname}${search}${hash}`;
    window.location.assign(`/sign-in?redirect=${encodeURIComponent(here)}`);
  }, [isLoading, isAuthenticated, pathname, search, hash]);

  if (isLoading || !isAuthenticated) return null; // admin.html's loader

  if (!isPlatformAdmin) {
    return (
      <AuthLayout title="Not for this account">
        <div className="space-y-6 text-center">
          <p className="text-ink">This area is for whoever runs this installation of Madrona.</p>
          <a href="/" className="btn-primary block w-full font-medium">Back to Madrona</a>
        </div>
      </AuthLayout>
    );
  }
  return <>{children}</>;
}

/** A page's old address, with whatever was in it. */
function MovedJob() {
  const { jobId = '' } = useParams<{ jobId: string }>();
  return <Navigate to={`/organizations/set-up/${encodeURIComponent(jobId)}`} replace />;
}

function MovedOrganization({ to }: { to: 'people' | 'apps' }) {
  const { orgId = '' } = useParams<{ orgId: string }>();
  return <Navigate to={`/organizations/${encodeURIComponent(orgId)}/${to}`} replace />;
}

export function InstallationRoutes() {
  return (
    <Routes>
      <Route element={<InstallationLayout />}>
        <Route index element={<OverviewPage />} />
        <Route path="organizations" element={<OrganizationsPage />} />
        <Route path="organizations/new" element={<NewOrganizationPage />} />
        <Route path="organizations/set-up" element={<SetupJobsPage />} />
        <Route path="organizations/set-up/:jobId" element={<SetupJobPage />} />
        <Route path="organizations/:organizationId" element={<OrganizationDetailsPage />} />
        <Route path="organizations/:organizationId/apps" element={<OrganizationAppsPage />} />
        <Route path="organizations/:organizationId/people" element={<OrganizationPeoplePage />} />
        <Route path="organizations/:organizationId/people/import" element={<ImportPeoplePage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="activity/organizations" element={<OrganizationActivityPage />} />
        <Route path="activity/email" element={<EmailActivityPage />} />
        <Route path="errors" element={<ErrorsPage />} />
        <Route path="guide" element={<GuideUsagePage />} />
        <Route path="guide/instructions" element={<GuideInstructionsPage />} />
        <Route path="permissions" element={<PermissionsPage />} />
        <Route path="server" element={<ServerPage />} />

        {/* Where these were until 1.3 */}
        <Route path="provision-jobs" element={<Navigate to="/organizations/set-up" replace />} />
        <Route path="provision-jobs/:jobId" element={<MovedJob />} />
        <Route path="organizations/:orgId/admin/users" element={<MovedOrganization to="people" />} />
        <Route path="organizations/:orgId/admin/app-subscriptions" element={<MovedOrganization to="apps" />} />
        <Route path="subscriptions" element={<Navigate to="/organizations" replace />} />
        <Route path="bulk-import" element={<Navigate to="/organizations" replace />} />
        <Route path="logs" element={<Navigate to="/activity" replace />} />
        <Route path="guide-analytics" element={<Navigate to="/guide" replace />} />
        <Route path="system-prompts" element={<Navigate to="/guide/instructions" replace />} />

        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export default function AdminApp() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider>
          <ToastProvider>
            <AuthProvider>
              <BrowserRouter basename="/admin">
                <RequireAdmin>
                  <InstallationRoutes />
                </RequireAdmin>
              </BrowserRouter>
            </AuthProvider>
          </ToastProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
