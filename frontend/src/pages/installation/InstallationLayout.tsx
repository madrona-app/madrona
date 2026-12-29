import { Suspense, useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { ArrowLeft, Building2, Bug, LayoutDashboard, LogOut, Menu, ScrollText, Server, ShieldCheck, Sparkles, X } from 'lucide-react';
import { useAuth } from '../../hooks/useAuth';
import { QueryBoundary } from '../../components/QueryBoundary';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { Wordmark } from '../../components/Wordmark';

const NAV = [
  { to: '/', icon: LayoutDashboard, label: 'Overview', end: true },
  { to: '/organizations', icon: Building2, label: 'Organizations' },
  { to: '/activity', icon: ScrollText, label: 'Activity' },
  { to: '/errors', icon: Bug, label: 'Errors' },
  { to: '/guide', icon: Sparkles, label: 'Guide' },
  { to: '/permissions', icon: ShieldCheck, label: 'Permissions' },
  { to: '/server', icon: Server, label: 'Server' },
];

/**
 * The area for whoever runs this installation of Madrona, as opposed to one
 * organization in it. It's an entry of its own (admin.html), so the way back
 * to the rest is a link and not a route.
 */
export function InstallationLayout() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);

  const signOut = async () => {
    await logout();
    window.location.assign('/sign-in');
  };

  return (
    <div className="flex h-screen flex-col sm:flex-row">
      <a
        href="#installation-main"
        className="sr-only focus-visible:not-sr-only focus-visible:absolute focus-visible:left-2 focus-visible:top-2 focus-visible:z-50 focus-visible:rounded focus-visible:bg-parchment focus-visible:px-4 focus-visible:py-2 focus-visible:text-ink focus-visible:shadow-lg"
      >
        Skip to main content
      </a>

      <aside className="sidebar !h-auto shrink-0 sm:!h-full sm:w-60" aria-label="Installation">
        <div className="flex items-center justify-between gap-3 px-4 py-3 sm:border-b sm:border-parchment/10 sm:py-4">
          <p className="m-0 leading-tight">
            <span className="block font-serif text-2xl font-semibold text-parchment"><Wordmark /></span>
            <span className="block text-sm text-parchment/70">Installation</span>
          </p>
          <button
            type="button"
            className="rounded p-2 text-parchment focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-parchment/60 sm:hidden"
            aria-expanded={open}
            aria-controls="installation-menu"
            onClick={() => setOpen((o) => !o)}
          >
            {open ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
            <span className="sr-only">Menu</span>
          </button>
        </div>

        <div id="installation-menu" className={`${open ? 'flex' : 'hidden'} min-h-0 flex-1 flex-col overflow-y-auto pb-3 sm:flex sm:py-3`}>
          <nav aria-label="Installation">
            {NAV.map(({ to, icon: Icon, label, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                onClick={() => setOpen(false)}
                className={({ isActive }) => `sidebar-nav-item !text-sm${isActive ? ' sidebar-nav-item--active' : ''}`}
              >
                <Icon size={18} className="sidebar-nav-item-icon" aria-hidden="true" />
                <span className="sidebar-nav-item-label">{label}</span>
              </NavLink>
            ))}
          </nav>

          <div className="mt-auto border-t border-parchment/10 pt-3">
            <p className="mx-6 mb-2 truncate text-xs text-parchment/70" title={user?.email ?? undefined}>{user?.email}</p>
            <a href="/" className="sidebar-nav-item !text-sm">
              <ArrowLeft size={18} className="sidebar-nav-item-icon" aria-hidden="true" />
              Back to Madrona
            </a>
            <button type="button" onClick={signOut} className="sidebar-nav-item !text-sm w-[calc(100%-1rem)] text-left">
              <LogOut size={18} className="sidebar-nav-item-icon" aria-hidden="true" />
              Sign out
            </button>
          </div>
        </div>
      </aside>

      <main id="installation-main" className="app-canvas-bg min-h-0 min-w-0 flex-1 overflow-auto" tabIndex={-1}>
        <QueryBoundary sectionName="Installation">
          <Suspense fallback={<div className="flex justify-center py-24"><MadronaLoader /></div>}>
            <Outlet />
          </Suspense>
        </QueryBoundary>
      </main>
    </div>
  );
}
