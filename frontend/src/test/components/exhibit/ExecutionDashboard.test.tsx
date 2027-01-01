import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import ExecutionDashboard from '../../../components/exhibit/ExecutionDashboard';
import { apiFetch } from '../../../lib/apiClient';

vi.mock('../../../lib/apiClient', async () => ({
  ...(await vi.importActual<typeof import('../../../lib/apiClient')>('../../../lib/apiClient')),
  apiFetch: vi.fn(),
}));
const fetchApi = vi.mocked(apiFetch);

const shipment = { shipment_id: 's', carrier: '', ship_date: null, expected_arrival: null };
const data = {
  checklist: { total: 4, completed: 1, blocked: 1, overdue: 0, completion_pct: 25 },
  info_requests: { total: 0, overdue: 0, missing_required: 0 },
  shipments: {
    total: 2, in_transit: 1, delayed: 0, upcoming_count: 2,
    upcoming: [
      { ...shipment, shipment_id: 'a', shipment_number: 'IN-1', direction: 'inbound', expected_arrival: '2027-03-04' },
      { ...shipment, shipment_id: 'b', shipment_number: 'OUT-1', direction: 'outbound', ship_date: '2027-03-05', expected_arrival: '2027-03-09' },
    ],
  },
  loans: { total: 1, active: 1, missing_agreements: 1, missing_insurance: 0 },
  budget: { estimated_total: 1000, actual_total: 1250, delta: 250, variance_pct: 25, currency: 'USD', line_count: 1 },
};

function dashboard() {
  const onOpenSection = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ExecutionDashboard organizationId="org-1" exhibitionId="ex-1" onOpenSection={onOpenSection} />
    </QueryClientProvider>
  );
  return onOpenSection;
}

describe('ExecutionDashboard', () => {
  beforeEach(() => {
    fetchApi.mockReset();
  });

  it('opens the section each card is about', async () => {
    const user = userEvent.setup();
    fetchApi.mockResolvedValue(data as never);
    const onOpenSection = dashboard();
    for (const title of ['Tasks', 'Shipments', 'Loans', 'Budget']) {
      await user.click(await screen.findByRole('button', { name: title }));
    }
    expect(onOpenSection.mock.calls.flat()).toEqual(['checklist', 'logistics', 'loans', 'budget']);
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('says when a shipment arrives or ships, by its own date', async () => {
    fetchApi.mockResolvedValue(data as never);
    dashboard();
    expect((await screen.findByText(/IN-1/)).textContent).toMatch(/arrives .*4/);
    expect(screen.getByText(/OUT-1/).textContent).toMatch(/ships .*5/);
  });

  it('shows info requests only where there are any', async () => {
    fetchApi.mockResolvedValue(data as never);
    dashboard();
    await screen.findByText('Budget');
    expect(screen.queryByText('Info Requests')).not.toBeInTheDocument();
  });

  it('shows overdue info requests, which have no section to open', async () => {
    fetchApi.mockResolvedValue({ ...data, info_requests: { total: 2, overdue: 1, missing_required: 1 } } as never);
    dashboard();
    expect(await screen.findByText('Info Requests')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Info Requests' })).not.toBeInTheDocument();
  });

  it('says what is not there yet, and not that it is complete', async () => {
    fetchApi.mockResolvedValue({
      ...data,
      checklist: { total: 0, completed: 0, blocked: 0, overdue: 0, completion_pct: 0 },
      loans: { total: 0, active: 0, missing_agreements: 0, missing_insurance: 0 },
    } as never);
    dashboard();
    expect(await screen.findByText('No tasks yet')).toBeInTheDocument();
    expect(screen.getByText('No loans yet')).toBeInTheDocument();
  });

  it('shows a reason it can be read by, and tries again', async () => {
    const user = userEvent.setup();
    fetchApi.mockRejectedValueOnce(new Error('Exhibition not found')).mockResolvedValue(data as never);
    dashboard();
    expect(await screen.findByRole('alert')).toHaveTextContent('Exhibition not found');
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Tasks')).toBeInTheDocument();
  });
});
