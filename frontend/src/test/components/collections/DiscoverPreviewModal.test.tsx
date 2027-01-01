import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DiscoverPreviewModal } from '../../../components/collections/DiscoverPreviewModal';

// The reply the server gives, through the same checks as in the app.
vi.mock('../../../lib/api/_utils', async (original) => ({
  ...(await original<typeof import('../../../lib/api/_utils')>()),
  apiFetch: vi.fn().mockResolvedValue({
    object_id: 'o-1', object_number: '1985.12', title: 'Dory',
    creators: [{ name: 'Ada Builder', role: 'maker', qualifier: null }, { name: 'Kit Marsh', role: 'painter', qualifier: null }],
    materials: [], techniques: [], measurements: [], inscriptions: [], media: [], has_image: false,
    is_currently_discoverable: false, unpublished_media_count: 0, preview_warnings: [],
  }),
}));

describe('DiscoverPreviewModal', () => {
  it('opens for an object that has makers, and names them', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DiscoverPreviewModal onClose={() => {}} organizationId="org-1" objectId="o-1" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Ada Builder, Kit Marsh')).toBeInTheDocument();
  });
});
