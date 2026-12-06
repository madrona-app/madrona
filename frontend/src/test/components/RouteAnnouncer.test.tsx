/**
 * RouteAnnouncer: a page opened without a page load is said by its title, or,
 * when the control that had focus went with the old page, focus goes to the
 * new page's heading.
 */
import { describe, it, expect, beforeEach } from 'vitest';
import { useEffect } from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter, Link, Route, Routes, useNavigate } from 'react-router-dom';
import { RouteAnnouncer } from '../../components/RouteAnnouncer';

function Page({ title, children }: { title: string; children?: React.ReactNode }) {
  useEffect(() => { document.title = title; }, [title]);
  return <main><h1>{title.split(' · ')[0]}</h1>{children}</main>;
}

function GoButton() {
  const navigate = useNavigate();
  return <button type="button" onClick={() => navigate('/made')}>Add to the catalog</button>;
}

function renderApp() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <RouteAnnouncer />
      <nav><Link to="/loans">Loans</Link> <Link to="/?q=river">Search</Link></nav>
      <Routes>
        <Route path="/" element={<Page title="Catalog · Library"><GoButton /></Page>} />
        <Route path="/loans" element={<Page title="Loans · Library" />} />
        <Route path="/made" element={<Page title="The River at Night · Library" />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('RouteAnnouncer', () => {
  beforeEach(() => { document.title = 'Madrona'; });

  it('says nothing for the page first loaded', async () => {
    renderApp();
    await act(async () => { await new Promise((r) => setTimeout(r, 300)); });
    expect(screen.getByTestId('route-announcer')).toHaveTextContent('');
  });

  it('says the new page by its title, leaving focus on the link that is still there', async () => {
    renderApp();
    const loans = screen.getByRole('link', { name: 'Loans' });
    loans.focus();
    fireEvent.click(loans);
    await waitFor(() => expect(screen.getByTestId('route-announcer')).toHaveTextContent('Loans · Library'));
    expect(screen.getByRole('link', { name: 'Loans' })).toHaveFocus();
  });

  it('puts focus on the new page\'s heading when the control that had it is gone', async () => {
    renderApp();
    const add = screen.getByRole('button', { name: 'Add to the catalog' });
    add.focus();
    fireEvent.click(add);
    await waitFor(() => expect(screen.getByRole('heading', { level: 1, name: 'The River at Night' })).toHaveFocus());
    // Read as the heading it is focused on; not said twice.
    expect(screen.getByTestId('route-announcer')).toHaveTextContent('');
  });

  it('a change of the query string alone is not a new page', async () => {
    renderApp();
    fireEvent.click(screen.getByRole('link', { name: 'Search' }));
    await act(async () => { await new Promise((r) => setTimeout(r, 300)); });
    expect(screen.getByTestId('route-announcer')).toHaveTextContent('');
  });
});
