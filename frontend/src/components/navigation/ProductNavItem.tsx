import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { useSidebar } from '../../contexts/SidebarContext';
import { buildPath, holdsActiveItem, isNavItemActive, type NavItem, type NavIcon } from '../../lib/navigationConfig';
import { TaskCountBadge } from '../work/MyTasks';
import { ApprovalCountBadge } from '../work/ApprovalCountBadge';
import { DraftsCountBadge } from '../work/DraftsCountBadge';
import { PlanCountBadge } from '../work/PlanCountBadge';

const OPENED_KEY = 'madrona.sidebar.navItems';
const CLOSED_KEY = 'madrona.sidebar.navItemsClosed';

function storedIds(key: string): string[] {
  try {
    const ids: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
    return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string') : [];
  } catch {
    return [];
  }
}

/** Whether someone opened or closed this group themselves; null if neither. */
function storedChoice(id: string): boolean | null {
  if (storedIds(OPENED_KEY).includes(id)) return true;
  return storedIds(CLOSED_KEY).includes(id) ? false : null;
}

function storeChoice(id: string, open: boolean): void {
  try {
    for (const [key, has] of [[OPENED_KEY, open], [CLOSED_KEY, !open]] as const) {
      const others = storedIds(key).filter((other) => other !== id);
      localStorage.setItem(key, JSON.stringify(has ? [...others, id] : others));
    }
  } catch {
    // Storage unavailable: the choice lasts as long as the page.
  }
}

// Map badge IDs to components
function NavBadge({ badgeId }: { badgeId: NavItem['badgeId'] }) {
  if (badgeId === 'task-count') return <TaskCountBadge className="ml-auto" />;
  if (badgeId === 'approval-count') return <ApprovalCountBadge className="ml-auto" />;
  if (badgeId === 'draft-count') return <DraftsCountBadge className="ml-auto" />;
  if (badgeId === 'plan-count') return <PlanCountBadge className="ml-auto" />;
  return null;
}

interface ProductNavItemProps {
  item: NavItem;
  orgId: string | null | undefined;
  /** Every page in the menu (navPages), to tell which of them is being shown. */
  pages: NavItem[];
}

export function ProductNavItem({ item, orgId, pages }: ProductNavItemProps) {
  const location = useLocation();
  const { isCollapsed, setCollapsed } = useSidebar();

  const isActive = isNavItemActive(item, pages, location.pathname, orgId);
  const hasActiveChild = holdsActiveItem(item, pages, location.pathname, orgId);

  // A group is open or closed as someone left it. Until they choose, it is
  // open if it starts so, or once they have been to a page in it.
  const [choice, setChoice] = useState(() => storedChoice(item.id));
  const [visited, setVisited] = useState(hasActiveChild);
  if (hasActiveChild && !visited) setVisited(true);
  const isExpanded = choice ?? (!!item.defaultExpanded || visited);
  const setIsExpanded = (open: boolean) => {
    setChoice(open);
    storeChoice(item.id, open);
  };

  // Handle both Lucide icons (as components) and react-icons (as functions)
  const Icon = item.icon as React.ComponentType<{ size?: number; className?: string; 'aria-hidden'?: boolean | 'true' | 'false' }>;
  const childrenId = `sidebar-nav-children-${item.id}`;

  // If item has children, render as expandable section
  if (item.children && item.children.length > 0) {
    return (
      <div className="sidebar-nav-group">
        {item.path ? (
          // Has both path and children - clickable link with expand toggle
          <div className="sidebar-nav-item-wrapper">
            <Link
              to={buildPath(item.path, orgId)}
              data-tour={item.dataTour}
              className={`sidebar-nav-item sidebar-nav-item--parent ${isActive ? 'sidebar-nav-item--active' : ''}`}
              aria-current={isActive ? 'page' : undefined}
            >
              <Icon size={16} className="sidebar-nav-item-icon" aria-hidden="true" />
              <span className="sidebar-nav-item-label">{item.label}</span>
              {!isCollapsed && item.badgeId && <NavBadge badgeId={item.badgeId} />}
            </Link>
            {!isCollapsed && (
              <button
                type="button"
                onClick={() => setIsExpanded(!isExpanded)}
                className="sidebar-nav-expand-btn"
                aria-expanded={isExpanded}
                aria-controls={isExpanded ? childrenId : undefined}
                aria-label={`${item.label} subpages`}
              >
                {isExpanded ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
              </button>
            )}
            {isCollapsed && (
              <span className="sidebar-tooltip" aria-hidden="true">
                {item.label}
              </span>
            )}
          </div>
        ) : isCollapsed ? (
          // Collapsed: clicking section header expands sidebar and reveals children
          <button
            onClick={() => {
              setCollapsed(false);
              setIsExpanded(true);
            }}
            className={`sidebar-nav-item ${hasActiveChild ? 'sidebar-nav-item--active' : ''}`}
            aria-label={`Expand ${item.label}${hasActiveChild ? ', contains current page' : ''}`}
          >
            <Icon size={16} className={`sidebar-nav-item-icon ${item.accent === 'studio' ? 'text-studio' : ''}`} aria-hidden="true" />
            <span className={`sidebar-nav-item-label ${item.accent === 'studio' ? 'text-studio font-medium' : ''}`}>{item.label}</span>
            <span className="sidebar-tooltip" aria-hidden="true">
              {item.label}
            </span>
          </button>
        ) : (
          // Expanded: section header toggles children visibility
          <button
            type="button"
            onClick={() => setIsExpanded(!isExpanded)}
            className="sidebar-nav-item sidebar-nav-item--section"
            aria-expanded={isExpanded}
            aria-controls={isExpanded ? childrenId : undefined}
            aria-label={`Toggle ${item.label || 'section'}${hasActiveChild ? ', contains current page' : ''}`}
          >
            <Icon size={16} className={`sidebar-nav-item-icon ${item.accent === 'studio' ? 'text-studio' : ''}`} aria-hidden="true" />
            <span className={`sidebar-nav-item-label ${item.accent === 'studio' ? 'text-studio font-medium' : ''}`}>{item.label}</span>
            {item.badgeId && <NavBadge badgeId={item.badgeId} />}
            <span className="sidebar-nav-expand-icon">
              {isExpanded ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
            </span>
          </button>
        )}

        {/* Children */}
        {!isCollapsed && isExpanded && (
          <div id={childrenId} className="sidebar-nav-children">
            {item.children.map(child => (
              <ProductNavItem key={child.id} item={child} orgId={orgId} pages={pages} />
            ))}
          </div>
        )}
      </div>
    );
  }

  // Simple item without children
  if (!item.path) return null;

  const path = buildPath(item.path, orgId);

  return (
    <Link
      to={path}
      data-tour={item.dataTour}
      className={`sidebar-nav-item ${isActive ? 'sidebar-nav-item--active' : ''}`}
      aria-current={isActive ? 'page' : undefined}
    >
      <Icon size={16} className="sidebar-nav-item-icon" aria-hidden="true" />
      <span className="sidebar-nav-item-label">{item.label}</span>
      {!isCollapsed && item.badgeId && <NavBadge badgeId={item.badgeId} />}
      {isCollapsed && (
        <span className="sidebar-tooltip" aria-hidden="true">
          {item.label}
        </span>
      )}
    </Link>
  );
}

interface AdminNavItemProps {
  item: {
    id: string;
    label: string;
    path: string;
    icon: NavIcon;
  };
  orgId: string | null | undefined;
}

export function AdminNavItem({ item, orgId }: AdminNavItemProps) {
  const location = useLocation();
  const { isCollapsed } = useSidebar();

  const path = buildPath(item.path, orgId);
  const isActive = location.pathname.startsWith(path);

  const Icon = item.icon as React.ComponentType<{ size?: number; className?: string; 'aria-hidden'?: boolean | 'true' | 'false' }>;

  return (
    <Link
      to={path}
      className={`sidebar-nav-item ${isActive ? 'sidebar-nav-item--active' : ''}`}
      aria-current={isActive ? 'page' : undefined}
    >
      <Icon size={16} className="sidebar-nav-item-icon" aria-hidden="true" />
      <span className="sidebar-nav-item-label">{item.label}</span>
      {isCollapsed && (
        <span className="sidebar-tooltip" aria-hidden="true">
          {item.label}
        </span>
      )}
    </Link>
  );
}
