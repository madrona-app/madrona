import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import DataPreviewModal from '../../components/DataPreviewModal';

vi.mock('../../lib/api', () => ({
  previewConnectorData: vi.fn(),
}));

import { previewConnectorData } from '../../lib/api';
const mockPreview = vi.mocked(previewConnectorData);

const object = { id: 'o-1', name: 'Customers', type: 'table' as const, path: ['shop', 'Customers'] };

function renderModal() {
  return render(<DataPreviewModal onClose={vi.fn()} instanceId="i-1" object={object} />);
}

describe('DataPreviewModal', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows the object name in the title', async () => {
    mockPreview.mockResolvedValue({ columns: [], rows: [], truncated: false } as never);
    renderModal();
    await waitFor(() => {
      expect(screen.getByText(/Customers/)).toBeInTheDocument();
    });
  });

  it('calls previewConnectorData when opened', async () => {
    mockPreview.mockResolvedValue({ columns: ['id'], rows: [], truncated: false } as never);
    renderModal();
    await waitFor(() => {
      expect(mockPreview).toHaveBeenCalledWith('i-1', object, 100);
    });
  });

  it('renders rows in table when data returned', async () => {
    mockPreview.mockResolvedValue({
      columns: ['id', 'name'],
      rows: [{ id: '1', name: 'Alice' }, { id: '2', name: 'Bob' }],
      truncated: false,
    } as never);
    renderModal();
    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
      expect(screen.getByText('Bob')).toBeInTheDocument();
    });
  });

  it('shows error message when API fails', async () => {
    mockPreview.mockRejectedValue(new Error('boom'));
    renderModal();
    await waitFor(() => {
      expect(screen.getByText(/boom/)).toBeInTheDocument();
    });
  });

  it('renders column headers', async () => {
    mockPreview.mockResolvedValue({
      columns: ['email', 'phone'],
      rows: [{ email: 'a@x.com', phone: '555-1234' }],
      truncated: false,
    } as never);
    renderModal();
    await waitFor(() => {
      expect(screen.getByText('email')).toBeInTheDocument();
      expect(screen.getByText('phone')).toBeInTheDocument();
    });
  });

  it('says when there are more rows than it shows', async () => {
    mockPreview.mockResolvedValue({ columns: ['id'], rows: [{ id: 1 }], truncated: true });
    renderModal();
    expect(await screen.findByText('The first 1 rows; there are more')).toBeInTheDocument();
  });
});
