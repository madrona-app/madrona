import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { KeptPostedVisitors } from '../../pages/guide/KeptPostedVisitors';
import * as api from '../../lib/api/visitorInsights';

vi.mock('../../lib/api/visitorInsights', () => ({
  getKeptPostedVisitors: vi.fn(),
  getKeptPostedVisitor: vi.fn(),
}));
vi.mock('../../contexts/useOrganization', () => ({
  useOrganization: () => ({ activeOrganizationId: 'org-1' }),
}));

const ADA = {
  visitor_id: 'v-1', email: 'ada@example.com', display_name: null, locale: 'en', visit_count: 3,
  last_seen_at: '2026-12-01T12:00:00Z', keep_posted_since: '2026-11-15T12:00:00Z',
};

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><KeptPostedVisitors /></MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getKeptPostedVisitors).mockResolvedValue({
    total: 1, visitors: [{ ...ADA, highlights: [{ kind: 'creator', label: 'Claude Monet' }] }],
  });
  vi.mocked(api.getKeptPostedVisitor).mockResolvedValue({
    ...ADA,
    interests: [{
      kind: 'creator', label: 'Claude Monet', record_id: null, object_count: 12, last_at: '2026-12-01T12:00:00Z',
      objects: [{ object_id: 'obj-1', object_number: 'A-1', title: 'Harbour at Dusk', how: 'asked', last_at: '2026-12-01T12:00:00Z' }],
    }],
  });
});

describe('KeptPostedVisitors', () => {
  it('lists each visitor with a few interests, and loads the rest when opened', async () => {
    renderPanel();
    const row = await screen.findByRole('button', { name: /ada@example.com/ });
    expect(row).toHaveTextContent('3 visits, last Dec 1, 2026');
    expect(row).toHaveTextContent('Claude Monet');
    expect(row).toHaveAttribute('aria-expanded', 'false');
    expect(api.getKeptPostedVisitor).not.toHaveBeenCalled();

    fireEvent.click(row);
    expect(await screen.findByRole('link', { name: 'Harbour at Dusk' }))
      .toHaveAttribute('href', '/organizations/org-1/collections/objects/obj-1');
    expect(row).toHaveAttribute('aria-expanded', 'true');
    expect(api.getKeptPostedVisitor).toHaveBeenCalledWith('v-1');
    expect(screen.getByText(/\+11/)).toBeInTheDocument();
    expect(screen.getByText('Asked to be kept posted on Nov 15, 2026.')).toBeInTheDocument();
  });

  it('says so when nobody has asked', async () => {
    vi.mocked(api.getKeptPostedVisitors).mockResolvedValue({ total: 0, visitors: [] });
    renderPanel();
    expect(await screen.findByText(/Nobody yet/)).toBeInTheDocument();
  });

  it('pages through a long list', async () => {
    vi.mocked(api.getKeptPostedVisitors).mockResolvedValue({ total: 30, visitors: [{ ...ADA, highlights: [] }] });
    renderPanel();
    expect(await screen.findByText('1–25 of 30')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(api.getKeptPostedVisitors).toHaveBeenLastCalledWith(25, 25));
    expect(await screen.findByText('26–30 of 30')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  });

  it('says when the list will not load', async () => {
    vi.mocked(api.getKeptPostedVisitors).mockRejectedValue(new Error('500'));
    renderPanel();
    expect(await screen.findByText('Could not load these visitors.')).toBeInTheDocument();
  });
});
