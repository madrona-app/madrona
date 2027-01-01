import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { VenueCardRenderer } from '../../../pages/content/components/blocks/VenueCardBlock';
import { apiFetch } from '../../../lib/api/_utils';

vi.mock('../../../lib/api/_utils', async (original) => ({
  ...(await original<typeof import('../../../lib/api/_utils')>()),
  apiFetch: vi.fn(),
}));

describe('VenueCardRenderer', () => {
  it("shows the venue and leads to its page", async () => {
    // As the backend sends it: the venue itself, not wrapped in `data`.
    vi.mocked(apiFetch).mockResolvedValue({ venue_id: 'v-1', name: 'Main Hall', slug: 'main-hall', exhibitions: [] });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/c/city']}>
          <Routes>
            <Route path="/c/:orgSlug" element={<VenueCardRenderer content={{ venue_slug: 'main-hall' }} />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole('link', { name: /main hall/i })).toHaveAttribute('href', '/c/city/visit/main-hall');
    expect(apiFetch).toHaveBeenCalledWith('/discover/city/venues/main-hall', { skipAuth: true });
  });
});
