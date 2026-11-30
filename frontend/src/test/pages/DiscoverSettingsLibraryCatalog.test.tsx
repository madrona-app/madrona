import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import DiscoverSettingsPage from '../../pages/collections/DiscoverSettingsPage';
import * as api from '../../lib/api';

vi.mock('../../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api')>();
  return {
    ...actual,
    getDiscoverConfig: vi.fn(),
    updateDiscoverConfig: vi.fn(),
    getDiscoverStats: vi.fn(),
    listPublishSchedules: vi.fn(),
  };
});
vi.mock('../../hooks/useAuth', () => ({ useAuth: () => ({ memberships: [{ organization_id: 'org-1', slug: 'museum' }] }) }));
vi.mock('../../pages/collections/discover/PortalMembersSection', () => ({ PortalMembersSection: () => null }));
vi.mock('../../components/audit/RecordHistoryButton', () => ({ RecordHistoryButton: () => null }));

const CONFIG = {
  config_id: 'c1', hero_media_id: null, page_title: null, page_subtitle: null, show_object_count: true,
  library_catalog_enabled: false, default_view_mode: 'grid', default_sort: 'relevance', header_logo_media_id: null,
  nav_items: null, featured_object_ids: null,
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/collections/discover/settings']}>
        <Routes>
          <Route path="/organizations/:orgId/collections/discover/settings" element={<DiscoverSettingsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getDiscoverConfig).mockResolvedValue(CONFIG as never);
  vi.mocked(api.updateDiscoverConfig).mockResolvedValue({ ...CONFIG, library_catalog_enabled: true } as never);
  vi.mocked(api.getDiscoverStats).mockResolvedValue({} as never);
  vi.mocked(api.listPublishSchedules).mockResolvedValue({ items: [], schedules: [] } as never);
});

describe('DiscoverSettingsPage: the library catalog switch', () => {
  it('is off by default, says what it publishes, and saves', async () => {
    renderPage();
    const box = await screen.findByRole('checkbox', { name: 'Show the library catalog' });
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(/without barcodes or staff notes/);
    fireEvent.click(box);
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/ }));
    await waitFor(() => expect(api.updateDiscoverConfig).toHaveBeenCalledWith(
      'org-1', expect.objectContaining({ library_catalog_enabled: true }),
    ));
  });
});
