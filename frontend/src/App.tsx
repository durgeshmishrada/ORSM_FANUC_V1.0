import { Component, lazy, Suspense } from 'react';
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from './app/theme';
import { SessionProvider, useSession } from './app/session';
import { LiveProvider } from './app/live';
import Landing from './pages/Landing';

const About = lazy(() => import('./pages/About'));
const LivePage = lazy(() => import('./features/live/LivePage'));
const MesPage = lazy(() => import('./features/mes/MesPage'));
const AssistantPage = lazy(() => import('./features/assistant/AssistantPage'));
const AlarmsPage = lazy(() => import('./features/alarms/AlarmsPage'));
const AccountPage = lazy(() => import('./features/account/AccountPage'));

const queryClient = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false } } });

function Loading() {
  return <div className="o-empty">Loading…</div>;
}

/** Signed-in users only; otherwise to the sign-in page, which returns here afterwards. */
function RequireSession({ children, permission }: { children: React.ReactNode; permission?: string }) {
  const { user, loading, can } = useSession();
  const location = useLocation();
  if (loading) return <Loading />;
  if (!user) return <Navigate to={`/?signin=${encodeURIComponent(location.pathname)}`} replace />;
  if (permission && !can(permission)) {
    return <div className="o-empty o-empty-bad" role="alert">Your role does not give access to this page. <Link to="/live">Back to Live</Link></div>;
  }
  return <>{children}</>;
}

/** A page that fails to draw shows its error instead of blanking the whole app. */
class PageBoundary extends Component<{ children: React.ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (this.state.error) {
      return (
        <div className="o-empty o-empty-bad" role="alert">
          This page hit an error: {this.state.error.message}.{' '}
          <a href="/live" onClick={() => this.setState({ error: null })}>Back to Live</a>
        </div>
      );
    }
    return this.props.children;
  }
}

function AppRoutes() {
  const location = useLocation();
  return (
    <PageBoundary key={location.pathname}>
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/about" element={<About />} />
        <Route path="/live" element={<RequireSession permission="live.read"><LivePage /></RequireSession>} />
        <Route path="/mes" element={<RequireSession permission="mes.read"><MesPage /></RequireSession>} />
        <Route path="/assistant" element={<RequireSession permission="ai.ask"><AssistantPage /></RequireSession>} />
        <Route path="/alarms" element={<RequireSession permission="audit.read"><AlarmsPage /></RequireSession>} />
        <Route path="/account" element={<RequireSession><AccountPage /></RequireSession>} />
        <Route path="/login" element={<Navigate to="/?signin=1" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
    </PageBoundary>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <SessionProvider onSignOut={() => queryClient.clear()}>
          <LiveProvider>
            <BrowserRouter>
              <AppRoutes />
            </BrowserRouter>
          </LiveProvider>
        </SessionProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
