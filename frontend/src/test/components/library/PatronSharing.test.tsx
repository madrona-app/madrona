import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import PatronSharing from '../../../components/library/PatronSharing';
import * as libraryApi from '../../../lib/api/library';
import { checkA11y } from '../../a11y';
import type { LibraryConsent, LibraryDisclosure, LibraryPatronSharing } from '../../../lib/api/library';
import { formatDayShort } from '../../../lib/formatters';

vi.mock('../../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../lib/api/library')>();
  return { ...actual, getPatronSharing: vi.fn(), givePatronConsent: vi.fn(), withdrawPatronConsent: vi.fn() };
});

const lib = vi.mocked(libraryApi);

const consent = (extra: Partial<LibraryConsent> = {}): LibraryConsent => ({
  consent_id: 'c1', recipient_id: 'r1', recipient: 'State ILL', given_at: '2026-12-01T15:00:00Z', given_by: 'Jo Reed',
  given_how: 'form', given_how_label: 'On a signed form', note: 'Form in the registration file', withdrawn_at: null,
  withdrawn_by: null, withdrawn_how: null, withdrawn_how_label: null, ...extra,
});

const disclosure = (extra: Partial<LibraryDisclosure> = {}): LibraryDisclosure => ({
  disclosure_id: 'd1', at: '2026-12-02T15:00:00Z', channel: 'sip2', recipient_id: 'r1', recipient: 'State ILL',
  account: 'ILL proxy', by: null, patron_id: 'p1', patron: 'Okafor, Ada', card_number: 'P-1', patrons: 1,
  what: 'Patron status', ...extra,
});

const SHARING: LibraryPatronSharing = {
  recipients: [
    { recipient_id: 'r1', name: 'State ILL', purpose: 'To check your card for interlibrary loan', is_active: true, consent: consent() },
    { recipient_id: 'r2', name: 'Consortium', purpose: 'The union catalog', is_active: true, consent: null },
  ],
  history: [
    consent(),
    consent({ consent_id: 'c0', recipient: 'Consortium', recipient_id: 'r2', given_at: '2026-10-01T15:00:00Z',
      withdrawn_at: '2026-11-01T15:00:00Z', withdrawn_by: 'Jo Reed', withdrawn_how: 'email', withdrawn_how_label: 'By email' }),
  ],
  disclosures: [disclosure({ on: '2026-12-02' })],
  disclosures_total: 1,
};

function renderSharing(canEdit = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PatronSharing orgId="org-1" patronId="p1" patronName="Ada Okafor" canEdit={canEdit} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  lib.getPatronSharing.mockResolvedValue(SHARING);
});

describe('PatronSharing', () => {
  it('says what each organization has from them, and what went where', async () => {
    const { container } = renderSharing();
    const ill = (await screen.findByText('State ILL')).closest('li') as HTMLElement;
    expect(within(ill).getByText(/^Agreed .*, on a signed form, recorded by Jo Reed\.$/)).toBeInTheDocument();
    expect(within(ill).getByText('Form in the registration file')).toBeInTheDocument();
    const consortium = screen.getByText('Consortium', { selector: 'p' }).closest('li') as HTMLElement;
    expect(within(consortium).getByText('Not agreed: nothing of theirs goes to it.')).toBeInTheDocument();
    expect(screen.getByText('Consents withdrawn (1)')).toBeInTheDocument();
    expect(screen.getByText(/Consortium: Agreed .* Withdrawn .*, by email, recorded by Jo Reed\./)).toBeInTheDocument();
    expect(screen.getByText('Patron status')).toBeInTheDocument();
    // Over SIP2: the library's day, as it is logged.
    expect(screen.getByText(formatDayShort('2026-12-02'))).toBeInTheDocument();
    expect(screen.getByText('· State ILL, through ILL proxy')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'the log' })).toHaveAttribute('href', '/organizations/org-1/library/sharing');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('records their agreement, how and with a note', async () => {
    lib.givePatronConsent.mockResolvedValue({
      ...SHARING, recipients: [SHARING.recipients[0], { ...SHARING.recipients[1], consent: consent({ recipient: 'Consortium', recipient_id: 'r2' }) }],
    });
    renderSharing();
    const record = await screen.findByRole('button', { name: 'Record their agreement: Consortium' });
    record.focus();
    fireEvent.click(record);
    const form = screen.getByRole('form', { name: 'Record: Consortium' });
    // The form takes focus from the button it replaced.
    expect(within(form).getByLabelText('How they agreed')).toHaveFocus();
    expect(within(form).getByText('They were told what it gets their data for: The union catalog')).toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText('How they agreed'), { target: { value: 'telephone' } });
    fireEvent.change(within(form).getByLabelText('Note (optional)'), { target: { value: 'Rang on Tuesday' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Record consent' }));
    await waitFor(() => expect(lib.givePatronConsent).toHaveBeenCalledWith('org-1', 'p1', {
      recipient_id: 'r2', how: 'telephone', note: 'Rang on Tuesday',
    }));
    await waitFor(() => expect(screen.queryByRole('form')).not.toBeInTheDocument());
    expect(screen.getByRole('status')).toHaveTextContent('Recorded: Ada Okafor agrees to Consortium.');
    // And gives it back to that organization's button.
    expect(screen.getByRole('button', { name: 'Withdraw consent: Consortium' })).toHaveFocus();
  });

  it('withdraws, and says when it could not', async () => {
    lib.withdrawPatronConsent.mockRejectedValueOnce(new Error('That consent was withdrawn already.'));
    lib.withdrawPatronConsent.mockResolvedValueOnce({ ...SHARING, recipients: [{ ...SHARING.recipients[0], consent: null }, SHARING.recipients[1]] });
    renderSharing();
    const withdraw = await screen.findByRole('button', { name: 'Withdraw consent: State ILL' });
    withdraw.focus();
    fireEvent.click(withdraw);
    // Cancelled: focus is back on the button.
    fireEvent.click(within(screen.getByRole('form', { name: 'Withdraw: State ILL' })).getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: 'Withdraw consent: State ILL' })).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Withdraw consent: State ILL' }));
    const form = screen.getByRole('form', { name: 'Withdraw: State ILL' });
    expect(within(form).queryByLabelText('Note (optional)')).not.toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText('How they withdrew'), { target: { value: 'email' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Withdraw consent' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('That consent was withdrawn already.');
    fireEvent.click(within(form).getByRole('button', { name: 'Withdraw consent' }));
    await waitFor(() => expect(lib.withdrawPatronConsent).toHaveBeenLastCalledWith('org-1', 'p1', 'c1', 'email'));
    // Neither organization has their consent now.
    await waitFor(() => expect(screen.getAllByText('Not agreed: nothing of theirs goes to it.')).toHaveLength(2));
  });

  it('read-only, nothing shared, and more than shown', async () => {
    lib.getPatronSharing.mockResolvedValue({ ...SHARING, disclosures_total: 70 });
    const { unmount } = renderSharing(false);
    expect(await screen.findByText('State ILL')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /consent/ })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'all of theirs' })).toHaveAttribute('href', '/organizations/org-1/library/sharing?patron=p1');
    unmount();
    lib.getPatronSharing.mockResolvedValue({ recipients: [], history: [], disclosures: [], disclosures_total: 0 });
    renderSharing();
    expect(await screen.findByText(/The library gives patron data to no other organization/)).toBeInTheDocument();
    expect(screen.getByText('Nothing of theirs has gone to another organization.')).toBeInTheDocument();
  });
});
