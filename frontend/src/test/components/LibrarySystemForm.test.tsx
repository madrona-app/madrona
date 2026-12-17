import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import LibrarySystemForm from '../../components/ill/LibrarySystemForm';
import * as illApi from '../../lib/api/ill';
import type { IllSavedConnection } from '../../lib/api/ill';
import { ApiError } from '../../lib/apiClient';
import { checkA11y } from '../a11y';

vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()),
  tryIllConnection: vi.fn(), createIllConnection: vi.fn(), updateIllConnection: vi.fn(),
}));

const tryIt = vi.mocked(illApi.tryIllConnection);
const SAVED: IllSavedConnection = {
  connector_instance_id: 'c1', type: 'library-system', name: 'Maple', is_active: true,
  config: { system: 'koha', host: 'maple.example.org', port: 210, database: 'biblios', copies: 'koha', password: '***REDACTED***' },
};
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

beforeEach(() => vi.clearAllMocks());

describe('LibrarySystemForm', () => {
  it('connects a library, tried out first', async () => {
    const onSaved = vi.fn();
    vi.mocked(illApi.createIllConnection).mockRejectedValueOnce(new ApiError('Give the port, a number from 1 to 65535', 422)).mockResolvedValue(SAVED);
    const { container } = render(<LibrarySystemForm orgId="org" onSaved={onSaved} />);
    expect((await checkA11y(container)).violations).toEqual([]);
    press('Save');
    expect(screen.getByRole('alert')).toHaveTextContent('Give the connection a name');
    type('Name', 'Maple');
    type('Z39.50 address', 'maple.example.org');
    tryIt.mockResolvedValue({ ok: true, message: 'It works, and says which copies are in.', found: 12, read: 5, copies: 9, knows_availability: true, library_codes: ['MAIN'], sample: ['Emma'] });
    press('Try it');
    expect(await screen.findByText('It works, and says which copies are in.')).toBeInTheDocument();
    expect(screen.getByText('MAIN')).toBeInTheDocument();
    expect(tryIt).toHaveBeenCalledWith('org', expect.objectContaining({ host: 'maple.example.org', port: 210, database: 'biblios', copies: 'koha', password: null }), undefined);
    // What was tried isn't what is there any more.
    type('Port', 'x');
    expect(screen.queryByText(/It works/)).not.toBeInTheDocument();
    press('Save');
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Give the port'));
    type('Port', '9999');
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(SAVED));
    expect(illApi.createIllConnection).toHaveBeenLastCalledWith('org', { type: 'library-system', name: 'Maple', config: expect.objectContaining({ port: 9999 }) });
  });

  it('keeps a saved password, changes it or removes it', async () => {
    const update = vi.mocked(illApi.updateIllConnection).mockResolvedValue(SAVED);
    const onSaved = vi.fn();
    render(<LibrarySystemForm orgId="org" instance={SAVED} onSaved={onSaved} />);
    const password = () => (update.mock.lastCall![2].config as Record<string, unknown>).password;
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(password()).toBe('***REDACTED***');
    fireEvent.click(screen.getByLabelText('Remove the saved password'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(2));
    expect(password()).toBeNull();
    type('Password (if it asks for one)', 'another');
    fireEvent.click(screen.getByLabelText('Search this catalog'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(3));
    expect(password()).toBe('another');
    expect(update.mock.lastCall![2].is_active).toBe(false);
  });

  it('says what went wrong when it is tried', async () => {
    tryIt.mockResolvedValueOnce({ ok: false, message: 'Nothing answered', found: null, read: null, copies: null, knows_availability: null, library_codes: [], sample: [] })
      .mockRejectedValueOnce(new Error('No network'));
    render(<LibrarySystemForm orgId="org" instance={SAVED} onSaved={vi.fn()} />);
    press('Try it');
    expect(await screen.findByText('Nothing answered')).toBeInTheDocument();
    expect(tryIt.mock.lastCall![2]).toBe('c1');
    press('Try it');
    expect(await screen.findByRole('alert')).toHaveTextContent('No network');
  });

  it('can check readers’ cards', async () => {
    const update = vi.mocked(illApi.updateIllConnection).mockResolvedValue(SAVED);
    const onSaved = vi.fn();
    const saved = { ...SAVED, config: { ...SAVED.config, sip_host: 'sip.example.org', sip_port: 6001, sip_password: '***REDACTED***' } };
    render(<LibrarySystemForm orgId="org" instance={saved} onSaved={onSaved} />);
    const config = () => update.mock.lastCall![2].config as Record<string, unknown>;
    tryIt.mockResolvedValue({
      ok: true, message: 'It works.', found: 1, read: 1, copies: 0, knows_availability: false, library_codes: [], sample: [],
      cards: { ok: false, message: 'It refused the user name and password' },
    });
    press('Try it');
    expect(await screen.findByText(/It refused the user name and password/)).toBeInTheDocument();
    type('SIP2 port', '6002');
    type('Institution (if it asks for one)', ' MAIN ');
    fireEvent.click(screen.getByLabelText('Connect to it securely (TLS)'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(config()).toMatchObject({
      sip_host: 'sip.example.org', sip_port: 6002, sip_tls: true, sip_institution: 'MAIN', sip_password: '***REDACTED***',
    });
    fireEvent.click(screen.getByLabelText('Remove the saved SIP2 password'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(2));
    expect(config().sip_password).toBeNull();
    // With no server, nothing of it is kept.
    type('SIP2 address', '');
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(3));
    expect(config()).toMatchObject({ sip_host: null, sip_port: null, sip_password: null });
  });

  it('can be copied into the shared catalog', async () => {
    const update = vi.mocked(illApi.updateIllConnection).mockResolvedValue(SAVED);
    const onSaved = vi.fn();
    const saved = { ...SAVED, config: { ...SAVED.config, harvest: 'oai', harvest_url: 'https://maple.example.org/oai', harvest_password: '***REDACTED***' } };
    const { container } = render(<LibrarySystemForm orgId="org" instance={saved} onSaved={onSaved} />);
    const config = () => update.mock.lastCall![2].config as Record<string, unknown>;
    expect(screen.getByLabelText('OAI-PMH address')).toHaveAccessibleDescription('Like https://catalog.example.org/cgi-bin/koha/oai.pl');
    expect((await checkA11y(container)).violations).toEqual([]);
    tryIt.mockResolvedValue({
      ok: true, message: 'It works.', found: 1, read: 1, copies: 0, knows_availability: false, library_codes: [], sample: [],
      cards: null, harvest: { ok: false, message: 'It wouldn’t let us in' },
    });
    press('Try it');
    expect(await screen.findByText(/Copying: It wouldn’t let us in/)).toBeInTheDocument();
    type('Set (if only part is copied)', 'books');
    type('User name for copying (if it asks for one)', 'madrona');
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(config()).toMatchObject({
      harvest: 'oai', harvest_url: 'https://maple.example.org/oai', harvest_set: 'books', harvest_user: 'madrona', harvest_password: '***REDACTED***',
    });
    fireEvent.click(screen.getByLabelText('Remove the saved password for copying'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(2));
    expect(config().harvest_password).toBeNull();
    type('How it’s copied', 'url');
    expect(screen.getByLabelText('Web address of the file')).toBeInTheDocument();
    expect(screen.queryByLabelText('Set (if only part is copied)')).not.toBeInTheDocument();
    type('How it’s copied', 'upload');
    expect(screen.queryByLabelText('Web address of the file')).not.toBeInTheDocument();
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(3));
    expect(config()).toMatchObject({ harvest: 'upload', harvest_url: null, harvest_password: null });
  });

  it('connects a library whose system can’t be searched', async () => {
    const update = vi.mocked(illApi.updateIllConnection).mockResolvedValue(SAVED);
    const onSaved = vi.fn();
    const { container } = render(<LibrarySystemForm orgId="org" instance={SAVED} onSaved={onSaved} />);
    const config = () => update.mock.lastCall![2].config as Record<string, unknown>;
    const searched = screen.getByLabelText('Its system can be searched from outside (Z39.50)');
    expect(searched).toBeChecked();
    fireEvent.click(searched);
    // Nothing is asked about searching it, and it has to be copied.
    for (const label of ['Z39.50 address', 'Port', 'User name (if it asks for one)', 'Searches at once']) {
      expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
    }
    expect(screen.getByLabelText('How it’s copied')).toHaveValue('upload');
    expect(screen.queryByRole('option', { name: 'It isn’t' })).not.toBeInTheDocument();
    expect(screen.getByText(/What was last copied is what is searched/)).toBeVisible();
    expect((await checkA11y(container)).violations).toEqual([]);
    // A system whose copies are usually in OPAC records has none to give.
    fireEvent.change(screen.getByRole('combobox', { name: 'Library system' }), { target: { value: 'sierra' } });
    expect(screen.getByLabelText('Where it says which copies are in')).toHaveValue('marc');
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(config()).toMatchObject({ system: 'sierra', asked: false, copies: 'marc', harvest: 'upload', password: null });
    expect(config()).not.toHaveProperty('host');
    expect(config()).not.toHaveProperty('port');
    // It can be told to ask again.
    fireEvent.click(searched);
    expect(screen.getByLabelText('Z39.50 address')).toHaveValue('maple.example.org');
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(2));
    expect(config()).toMatchObject({ asked: true, host: 'maple.example.org' });
  });

  it('opens one that isn’t asked as it was saved', () => {
    const saved = { ...SAVED, config: { system: 'koha', asked: false, copies: 'koha', harvest: 'upload' } };
    render(<LibrarySystemForm orgId="org" instance={saved} onSaved={vi.fn()} />);
    expect(screen.getByLabelText('Its system can be searched from outside (Z39.50)')).not.toBeChecked();
    expect(screen.queryByLabelText('Z39.50 address')).not.toBeInTheDocument();
  });

  it('names the field copies are in, for a system of its own kind', () => {
    render(<LibrarySystemForm orgId="org" instance={SAVED} onSaved={vi.fn()} />);
    expect(screen.queryByLabelText('MARC field')).not.toBeInTheDocument();
    type('Where it says which copies are in', 'custom');
    expect(screen.getByLabelText('MARC field')).toBeInTheDocument();
    expect(screen.getByLabelText('Due date subfield')).toBeInTheDocument();
  });
});
