/**
 * The sidebar's menu: groups open and close, the page being shown is marked
 * once, and people see only what they may use.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Link } from 'react-router-dom';
import { FileText, Folder } from 'lucide-react';
import { ProductNavItem } from '../../../components/navigation/ProductNavItem';
import {
  holdsActiveItem, isNavItemActive, navPages, products, visibleNavItems, type NavItem,
} from '../../../lib/navigationConfig';

vi.mock('../../../contexts/SidebarContext', () => ({ useSidebar: () => ({ isCollapsed: false, setCollapsed: vi.fn() }) }));

const page = (id: string, path: string, extra: Partial<NavItem> = {}): NavItem =>
  ({ id, label: id, path: `/organizations/:orgId/app${path}`, icon: FileText, ...extra });
const MENU: NavItem[] = [
  page('Home page', ''),
  { id: 'Open group', label: 'Open group', icon: Folder, defaultExpanded: true, children: [page('Desk', '/desk')] },
  { id: 'Closed group', label: 'Closed group', icon: Folder, children: [page('Rules', '/rules'), page('Rule types', '/rules/types')] },
];

function Menu({ items = MENU }: { items?: NavItem[] }) {
  return (
    <>
      <Link to="/organizations/o1/app/rules/types">Go</Link>
      <nav aria-label="Menu">
        {items.map((i) => <ProductNavItem key={i.id} item={i} orgId="o1" pages={navPages(items)} />)}
      </nav>
    </>
  );
}
const show = (path = '/organizations/o1/app') => render(<MemoryRouter initialEntries={[path]}><Menu /></MemoryRouter>);
const group = (name: string) => screen.getByRole('button', { name: new RegExp(`^Toggle ${name}`) });
const current = () => within(screen.getByRole('navigation')).getAllByRole('link', { current: 'page' }).map((l) => l.textContent);

beforeEach(() => localStorage.clear());

describe('a group in the menu', () => {
  it('starts open or closed as the menu says', () => {
    show();
    expect(group('Open group')).toHaveAttribute('aria-expanded', 'true');
    expect(group('Closed group')).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('link', { name: 'Rules' })).not.toBeInTheDocument();
  });

  it('opens when a page in it is shown', () => {
    show();
    fireEvent.click(screen.getByRole('link', { name: 'Go' }));
    expect(group('Closed group')).toHaveAttribute('aria-expanded', 'true');
    expect(current()).toEqual(['Rule types']);
  });

  it('stays as someone left it', () => {
    const { unmount } = show('/organizations/o1/app/rules');
    fireEvent.click(group('Open group'));
    fireEvent.click(group('Closed group'));
    unmount();
    show('/organizations/o1/app/rules');
    expect(group('Open group')).toHaveAttribute('aria-expanded', 'false');
    expect(group('Closed group')).toHaveAttribute('aria-expanded', 'false');
    expect(group('Closed group')).toHaveAccessibleName('Toggle Closed group, contains current page');
    fireEvent.click(group('Closed group'));
    expect(current()).toEqual(['Rules']);
  });

  it('works with unreadable saved choices', () => {
    localStorage.setItem('madrona.sidebar.navItems', '{"not": "a list"}');
    show();
    expect(group('Open group')).toHaveAttribute('aria-expanded', 'true');
  });
});

describe('the page being shown', () => {
  const at = (path: string) => navPages(MENU).filter((i) => isNavItemActive(i, navPages(MENU), path, 'o1')).map((i) => i.id);

  it('is the one with the longest address, in a group or not', () => {
    expect(at('/organizations/o1/app')).toEqual(['Home page']);
    expect(at('/organizations/o1/app/anything/else')).toEqual(['Home page']);
    expect(at('/organizations/o1/app/desk')).toEqual(['Desk']);
    expect(at('/organizations/o1/app/rules/types/4')).toEqual(['Rule types']);
    expect(at('/organizations/o1/app/rules/4')).toEqual(['Rules']);
    expect(at('/organizations/o2/app/rules')).toEqual([]);
  });

  it('is in its group and no other', () => {
    const inGroups = MENU.filter((i) => holdsActiveItem(i, navPages(MENU), '/organizations/o1/app/rules', 'o1'));
    expect(inGroups.map((i) => i.id)).toEqual(['Closed group']);
  });
});

describe('what people see', () => {
  const can = (...held: string[]) => ({ hasPermission: (p: string) => held.includes(p), hasAppAccess: (a: string) => a !== 'off' });

  it('is only what they may use, without groups left empty', () => {
    const items: NavItem[] = [
      page('All', '/all'),
      page('App off', '/off', { requiresApp: 'off' }),
      { id: 'g', label: 'g', icon: Folder, children: [page('A', '/a', { requiresPermission: 'a' }), page('B', '/b', { requiresPermission: 'b' })] },
    ];
    const seen = (access: ReturnType<typeof can>) => navPages(visibleNavItems(items, access)).map((i) => i.id);
    expect(seen(can('a'))).toEqual(['All', 'A']);
    expect(visibleNavItems(items, can()).map((i) => i.id)).toEqual(['All']);
  });

  it('in the Library, is the desk for people at the desk', () => {
    const library = products.find((p) => p.id === 'library')!;
    const labels = (items: NavItem[]) => items.map((i) => (i.children ? `${i.label}: ${i.children.map((c) => c.label).join(', ')}` : i.label));
    expect(labels(visibleNavItems(library.items, can('library.view', 'library.patrons.view', 'library.circulation.view')))).toEqual([
      'Catalog',
      'Desk: Loans, Holds, Patrons, Reading room, Fines, Notices',
      'Cataloging: To catalog, Names, Subjects, Labels, Inventory',
      'Reports',
      'Setup: Circulation rules, Calendar, Shelving locations, Material and loan types, Sharing patron data',
    ]);
    expect(labels(visibleNavItems(library.items, can('library.circulation.view')))).toEqual([
      'Desk: Loans, Holds, Reading room, Fines, Notices',
      'Setup: Circulation rules, Calendar',
    ]);
  });
});
