import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import ErrorsPage from '../../pages/installation/ErrorsPage';
import * as apiClient from '../../lib/apiClient';

vi.mock('../../lib/apiClient', () => ({
  apiFetch: vi.fn(),
}));

const mockApiFetch = vi.mocked(apiClient.apiFetch);

const groups = {
  items: [
    {
      fingerprint: 'fp-api',
      source: 'api',
      kind: 'ValueError',
      location: 'app/services/library_loans.py:88 in renew',
      route: '/api/library/loans/{loan_id}/renew',
      method: 'POST',
      count: 3,
      organizations: 2,
      first_seen: '2026-12-16T10:00:00Z',
      last_seen: '2026-12-17T09:30:00Z',
      release: '1.1.0',
    },
    {
      fingerprint: 'fp-browser',
      source: 'browser',
      kind: 'TypeError',
      location: null,
      route: '/library/patrons/:id',
      method: null,
      count: 1,
      organizations: 1,
      first_seen: '2026-12-17T08:00:00Z',
      last_seen: '2026-12-17T08:00:00Z',
      release: null,
    },
  ],
  total: 2,
  days: 7,
  retention_days: 30,
  alerts_to: 1,
  page: { limit: 50, offset: 0, has_more: false },
};

const occurrences = {
  fingerprint: 'fp-api',
  total: 3,
  items: [
    {
      id: 'e1',
      occurred_at: '2026-12-17T09:30:00Z',
      source: 'api',
      kind: 'ValueError',
      location: 'app/services/library_loans.py:88 in renew',
      route: '/api/library/loans/{loan_id}/renew',
      method: 'POST',
      message: 'No due date for loan 42',
      stack: 'Traceback (most recent call last):\n  File "app/services/library_loans.py", line 88, in renew',
      release: '1.1.0',
      request_id: 'req-1',
      user_agent: 'Mozilla/5.0',
      organization_id: 'org-1',
      organization_name: 'Canaan Public Library',
      user_id: 'u-1',
      alerted: true,
    },
  ],
};

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/errors" element={<ErrorsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('ErrorsPage', () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    mockApiFetch.mockImplementation(async (path: string) =>
      path.startsWith('/platform/errors?') ? groups : occurrences,
    );
  });

  it('lists errors by kind, and says how long they are kept and who is emailed', async () => {
    renderAt('/errors');
    expect(await screen.findByRole('button', { name: 'ValueError' })).toBeInTheDocument();
    expect(mockApiFetch).toHaveBeenCalledWith('/platform/errors?days=7&limit=50&offset=0', expect.anything());
    expect(screen.getByText(/deleted after 30 days/)).toBeInTheDocument();
    expect(screen.getByText(/emailed to 1 address, saying what kind and where, never its message/)).toBeInTheDocument();

    const rows = screen.getAllByRole('row');
    expect(within(rows[1]).getByText('app/services/library_loans.py:88 in renew · POST /api/library/loans/{loan_id}/renew')).toBeInTheDocument();
    expect(within(rows[2]).getByText('/library/patrons/:id')).toBeInTheDocument();
    expect(within(rows[2]).getByText('Browser')).toBeInTheDocument();
  });

  it('says when no one is emailed', async () => {
    mockApiFetch.mockResolvedValueOnce({ ...groups, alerts_to: 0 });
    renderAt('/errors');
    expect(await screen.findByText(/No one is emailed about them: set ERROR_ALERT_EMAILS/)).toBeInTheDocument();
  });

  it('filters by where and when', async () => {
    const user = userEvent.setup();
    renderAt('/errors');
    await screen.findByRole('button', { name: 'ValueError' });

    await user.click(screen.getByRole('button', { name: 'Browsers' }));
    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenLastCalledWith('/platform/errors?days=7&limit=50&offset=0&source=browser', expect.anything()),
    );
    await user.selectOptions(screen.getByRole('combobox'), '30');
    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenLastCalledWith('/platform/errors?days=30&limit=50&offset=0&source=browser', expect.anything()),
    );
  });

  it('opens one kind with its messages and stacks, as an alert email links to it', async () => {
    renderAt('/errors?fingerprint=fp-api');
    expect(await screen.findByRole('heading', { name: 'ValueError' })).toBeInTheDocument();
    expect(mockApiFetch).toHaveBeenCalledWith('/platform/errors/fp-api', expect.anything());
    expect(screen.getByText('No due date for loan 42')).toBeInTheDocument();
    expect(screen.getByText('Canaan Public Library')).toBeInTheDocument();
    expect(screen.getByText(/3 times, the latest 1 shown/)).toBeInTheDocument();
    expect(screen.getByText('Stack')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'All errors' })).toHaveAttribute('href', '/errors');
  });

  it('goes from the list to one kind', async () => {
    const user = userEvent.setup();
    renderAt('/errors');
    await user.click(await screen.findByRole('button', { name: 'ValueError' }));
    expect(await screen.findByText('No due date for loan 42')).toBeInTheDocument();
  });

  it('says when one kind is no longer kept', async () => {
    mockApiFetch.mockResolvedValueOnce({ fingerprint: 'gone', items: [], total: 0 });
    renderAt('/errors?fingerprint=gone');
    expect(await screen.findByText(/may have been deleted/)).toBeInTheDocument();
  });

  it('shows a failure to load', async () => {
    mockApiFetch.mockRejectedValueOnce(new Error('Forbidden'));
    renderAt('/errors');
    expect(await screen.findByRole('alert')).toHaveTextContent('Forbidden');
  });
});
