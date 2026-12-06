/**
 * FocusRescue: when the element that had focus leaves the page and nothing
 * puts focus anywhere, it goes to the heading of the section it was in.
 */
import { describe, it, expect } from 'vitest';
import { useState } from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { FocusRescue } from '../../components/FocusRescue';
import { rescueTarget } from '../../lib/focusWhenLost';

function Rows() {
  const [rows, setRows] = useState(['Atlas', 'Letters home']);
  const [asking, setAsking] = useState<string | null>(null);
  return (
    <main>
      <h1>Requests</h1>
      <button type="button">Elsewhere</button>
      <section aria-labelledby="open-h">
        <h2 id="open-h">Open</h2>
        <ul>
          {rows.map((r) => (
            <li key={r}>
              {r}
              <button type="button" onClick={() => setRows((now) => now.filter((x) => x !== r))}>Cancel {r}</button>
              <button type="button" onClick={() => setAsking(r)}>Remove {r}</button>
            </li>
          ))}
        </ul>
      </section>
      {asking && (
        <div role="dialog" aria-modal="true" aria-label="Remove it?">
          <button type="button" onClick={() => { setRows((now) => now.filter((x) => x !== asking)); setAsking(null); }}>Remove</button>
        </div>
      )}
    </main>
  );
}

function renderRows() {
  return render(<MemoryRouter><FocusRescue /><Rows /></MemoryRouter>);
}

describe('FocusRescue', () => {
  it('a removed row leaves focus on its section heading', async () => {
    renderRows();
    const cancel = screen.getByRole('button', { name: 'Cancel Atlas' });
    cancel.focus();
    fireEvent.click(cancel);
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Open' })).toHaveFocus());
  });

  it('a dialog that closes onto a removed button sends focus to that button\'s section', async () => {
    renderRows();
    const remove = screen.getByRole('button', { name: 'Remove Letters home' });
    remove.focus();
    fireEvent.click(remove);
    const confirm = screen.getByRole('button', { name: 'Remove' });
    confirm.focus();
    fireEvent.click(confirm);
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Open' })).toHaveFocus());
  });

  it('leaves focus alone when it is somewhere', async () => {
    renderRows();
    screen.getByRole('button', { name: 'Elsewhere' }).focus();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel Atlas' }));
    await act(async () => { await new Promise((r) => setTimeout(r, 250)); });
    expect(screen.getByRole('button', { name: 'Elsewhere' })).toHaveFocus();
  });

  it('with no section about it, the main heading', () => {
    render(<main><h1>Page</h1><div><p>x</p></div></main>);
    const div = screen.getByText('x').parentElement as HTMLElement;
    expect(rescueTarget([div])).toBe(screen.getByRole('heading', { name: 'Page' }));
  });
});
