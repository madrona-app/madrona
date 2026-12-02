import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibrarySelfCheckPage from '../../pages/library/LibrarySelfCheckPage';
import * as libraryApi from '../../lib/api/library';
import { checkA11y } from '../a11y';
import { doingsText } from '../../components/library/selfCheckText';
import type { LibrarySelfCheckAccount } from '../../lib/api/library';

vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLibrarySelfCheckAccounts: vi.fn(),
    addLibrarySelfCheckAccount: vi.fn(),
    updateLibrarySelfCheckAccount: vi.fn(),
    newLibrarySelfCheckPassword: vi.fn(),
    removeLibrarySelfCheckAccount: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);

const account = (id: string, name: string, extra: Partial<LibrarySelfCheckAccount> = {}): LibrarySelfCheckAccount => ({
  self_check_account_id: id, name, login: `sc${id.padEnd(10, '0')}`, institution_id: null, institution_sent: 'XxLib',
  may_lend: true, may_take_returns: true, may_take_payments: false, requires_pin: true, shares_contact: false,
  encoding: 'utf-8', allowed_networks: [], is_active: true, last_signed_in_at: null, last_signed_in_from: null,
  created_at: null, updated_at: null, ...extra,
});

const DOOR = account('a1', 'Front door', {
  allowed_networks: ['192.0.2.0/24'], last_signed_in_at: '2026-12-06T15:00:00Z', last_signed_in_from: '192.0.2.10',
});
const PROXY = account('a2', 'Proxy server', { may_lend: false, may_take_returns: false, is_active: false });

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/self-check']}>
        <Routes>
          <Route path="/organizations/:orgId/library/self-check" element={<LibrarySelfCheckPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  lib.getLibrarySelfCheckAccounts.mockResolvedValue({
    items: [DOOR, PROXY], server: { address: null, port: 6001, tls: false },
  });
});

describe('doingsText', () => {
  it('says what a machine may do', () => {
    expect(doingsText(DOOR)).toBe('Lends and renews and takes returns');
    expect(doingsText({ ...DOOR, may_take_payments: true })).toBe('Lends and renews, takes returns and takes payments');
    expect(doingsText(PROXY)).toBe('Checks patrons only');
    expect(doingsText({ ...PROXY, may_take_payments: true })).toBe('Takes payments');
  });
});

describe('LibrarySelfCheckPage', () => {
  it('lists the machines and where they connect, warning without TLS', async () => {
    const { container } = renderPage();
    const machines = await screen.findByRole('region', { name: 'Machines' });
    const items = within(machines).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Front door');
    expect(items[0]).toHaveTextContent('Lends and renews and takes returns');
    expect(items[0]).toHaveTextContent('Login sca100000000 · Needs the PIN · Library named “XxLib”');
    expect(items[0]).toHaveTextContent('Signs in from 192.0.2.0/24');
    expect(items[0]).toHaveTextContent(/Last signed in .* from 192\.0\.2\.10/);
    expect(items[1]).toHaveTextContent('Proxy serverNot in use');
    expect(items[1]).toHaveTextContent('Checks patrons only');
    expect(items[1]).toHaveTextContent('Never signed in');
    const connecting = screen.getByRole('region', { name: 'Connecting' });
    expect(connecting).toHaveTextContent("Machines connect to this server's address, port 6001.");
    expect(connecting).toHaveTextContent('Without TLS, SIP2 sends');
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('names the address and says nothing of TLS when it has it', async () => {
    lib.getLibrarySelfCheckAccounts.mockResolvedValue({ items: [], server: { address: 'sip.example.org:6001', tls: true, port: 6001 } });
    renderPage();
    const connecting = await screen.findByRole('region', { name: 'Connecting' });
    expect(connecting).toHaveTextContent('Machines connect to sip.example.org:6001, with TLS.');
    expect(connecting).not.toHaveTextContent('Without TLS');
    expect(screen.getByText('No machines yet.')).toBeInTheDocument();
  });

  it('adds a machine and shows its password once', async () => {
    lib.addLibrarySelfCheckAccount.mockResolvedValue({
      ...account('a3', 'Payment kiosk', { may_lend: false, may_take_returns: false, may_take_payments: true }),
      password: 'Pw0123456789abcdefABCDEF',
    });
    const { container } = renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a machine' }));
    const form = screen.getByRole('form', { name: 'Add a machine' });
    fireEvent.click(within(form).getByRole('button', { name: 'Add machine' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('Give the machine a name');
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: ' Payment kiosk ' } });
    fireEvent.click(within(form).getByRole('checkbox', { name: 'Lend and renew' }));
    fireEvent.click(within(form).getByRole('checkbox', { name: 'Take returns' }));
    fireEvent.click(within(form).getByRole('checkbox', { name: 'Take payments' }));
    expect(within(form).getByRole('checkbox', { name: 'Needs the patron’s PIN' })).toBeChecked();
    fireEvent.change(within(form).getByLabelText('Signs in only from (optional)'), { target: { value: '192.0.2.7\n198.51.100.0/24, ' } });
    fireEvent.change(within(form).getByLabelText('Character set'), { target: { value: 'cp850' } });
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(form).getByRole('button', { name: 'Add machine' }));
    await waitFor(() => expect(lib.addLibrarySelfCheckAccount).toHaveBeenCalledWith('org-1', {
      name: 'Payment kiosk', institution_id: null, may_lend: false, may_take_returns: false, may_take_payments: true,
      requires_pin: true, shares_contact: false, encoding: 'cp850', allowed_networks: ['192.0.2.7', '198.51.100.0/24'],
      is_active: true,
    }));
    const shown = await screen.findByRole('region', { name: 'Type these into the machine now' });
    expect(shown).toHaveTextContent('Loginsca300000000');
    expect(shown).toHaveTextContent('PasswordPw0123456789abcdefABCDEF');
    fireEvent.click(within(shown).getByRole('button', { name: "I've copied them" }));
    expect(screen.queryByRole('region', { name: 'Type these into the machine now' })).not.toBeInTheDocument();
  });

  it('says why the server refused a machine', async () => {
    lib.addLibrarySelfCheckAccount.mockRejectedValue(new Error('“lobby” is not an address or a network'));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a machine' }));
    const form = screen.getByRole('form', { name: 'Add a machine' });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Kiosk' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add machine' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('“lobby” is not an address or a network');
  });

  it('changes a machine and takes it out of use', async () => {
    lib.updateLibrarySelfCheckAccount.mockResolvedValue({ ...DOOR, is_active: false });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Change Front door' }));
    const form = screen.getByRole('form', { name: 'Change Front door' });
    expect(within(form).getByLabelText('Signs in only from (optional)')).toHaveValue('192.0.2.0/24');
    fireEvent.click(within(form).getByRole('checkbox', { name: 'In use' }));
    fireEvent.click(within(form).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(lib.updateLibrarySelfCheckAccount).toHaveBeenCalledWith('org-1', 'a1', expect.objectContaining({
      name: 'Front door', is_active: false, allowed_networks: ['192.0.2.0/24'],
    })));
    await waitFor(() => expect(screen.queryByRole('form', { name: 'Change Front door' })).not.toBeInTheDocument());
  });

  it('gives a new password only once confirmed', async () => {
    lib.newLibrarySelfCheckPassword.mockResolvedValue({ login: 'sca100000000', password: 'NewPassword0123456789abc' });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'New password for Front door' }));
    const dialog = await screen.findByRole('dialog', { name: 'A new password for Front door?' });
    expect(dialog).toHaveTextContent('The old password stops working at once');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Make a new password' }));
    await waitFor(() => expect(lib.newLibrarySelfCheckPassword).toHaveBeenCalledWith('org-1', 'a1'));
    expect(await screen.findByRole('region', { name: 'Type these into the machine now' })).toHaveTextContent('NewPassword0123456789abc');
  });

  it('removes a machine only once confirmed', async () => {
    lib.removeLibrarySelfCheckAccount.mockResolvedValue({ message: 'Self-check account removed' });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Proxy server' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove Proxy server?' });
    expect(lib.removeLibrarySelfCheckAccount).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(lib.removeLibrarySelfCheckAccount).toHaveBeenCalledWith('org-1', 'a2'));
  });

  it('says why the machines could not be loaded', async () => {
    lib.getLibrarySelfCheckAccounts.mockRejectedValue(new Error('Forbidden'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('The self-check machines could not be loaded: Forbidden');
  });
});
