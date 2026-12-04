import { describe, it, expect, beforeEach } from 'vitest';
import { act, render, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import { useEffect, useState } from 'react';
import DocumentTitleFromHeading from '../../components/DocumentTitleFromHeading';

function Loading() {
  // A page whose heading arrives with its data.
  const [title, setTitle] = useState<string | null>(null);
  useEffect(() => { const t = setTimeout(() => setTitle('The River at Night'), 20); return () => clearTimeout(t); }, []);
  return <main>{title ? <h1 data-page-title={title}>{title}<span>Book</span></h1> : <p>Loading…</p>}</main>;
}

let go: (path: string) => void = () => {};
function Navigator() {
  const navigate = useNavigate();
  useEffect(() => { go = navigate; }, [navigate]);
  return null;
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Navigator />
      <Routes>
        <Route element={<DocumentTitleFromHeading suffix="Library · Madrona" />}>
          <Route path="/library" element={<main><h1>Library</h1></main>} />
          <Route path="/library/loans" element={<main><h1>Loans</h1></main>} />
          <Route path="/library/record" element={<Loading />} />
          <Route path="/library/none" element={<main><p>No heading</p></main>} />
        </Route>
        <Route path="/elsewhere" element={<main><h1>Collections</h1></main>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => { document.title = 'Madrona'; });

describe('DocumentTitleFromHeading', () => {
  it('names the page by its heading, followed as it arrives and as pages change', async () => {
    renderAt('/library/loans');
    await waitFor(() => expect(document.title).toBe('Loans · Library · Madrona'));
    act(() => go('/library/record'));
    // The heading's own name for the page, not its badge.
    await waitFor(() => expect(document.title).toBe('The River at Night · Library · Madrona'));
    act(() => go('/library/none'));
    await waitFor(() => expect(document.title).toBe('Library · Madrona'));
  });

  it("doesn't say the app's name twice, and puts the title back on leaving", async () => {
    renderAt('/library');
    await waitFor(() => expect(document.title).toBe('Library · Madrona'));
    act(() => go('/elsewhere'));
    await waitFor(() => expect(document.title).toBe('Madrona'));
  });
});
