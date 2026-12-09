import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibrarySettingsPage from '../../pages/library/LibrarySettingsPage';
import * as libraryApi from '../../lib/api/library';
import * as discoverApi from '../../lib/api/discover';
import { AuthContext } from '../../contexts/AuthContext';
import { checkA11y } from '../a11y';

// manage: may change the settings, by the organization's settings permission,
// or (viaLibrary) by library.manage alone.
// publish: may publish to the public site (discover.publish).
const permissions = { manage: true, viaLibrary: false, publish: false };
vi.mock('../../hooks/usePermissions', () => ({
  usePermissions: () => ({
    hasPermission: (key: string) => (key === 'discover.publish' ? permissions.publish : permissions.manage
      && (key === 'library.edit' || key === (permissions.viaLibrary ? 'library.manage' : 'org.manage_settings'))),
  }),
}));
vi.mock('../../lib/api/discover', () => ({ getDiscoverConfig: vi.fn(), updateDiscoverConfig: vi.fn() }));
const discover = vi.mocked(discoverApi);
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return { ...actual, getLibrarySettings: vi.fn(), updateLibrarySettings: vi.fn(), getLibraryConnections: vi.fn(), getLibraryCovers: vi.fn(), startLibraryCoverRun: vi.fn(), getLibraryNoticeTexts: vi.fn() };
});
const lib = vi.mocked(libraryApi);
const COVERS: libraryApi.LibraryCovers = { enabled: true, source: 'Open Library', per_run: 300, with_isbn: 120, with_cover: 80, to_check: 30 };
const CONNECTIONS: libraryApi.LibraryConnections = {
  catalog_public: true, catalog_url: 'https://lib.example.org/c/town/library',
  oai_pmh_url: 'https://lib.example.org/api/discover/town/library/oai',
  sru_url: 'https://lib.example.org/api/discover/town/library/sru',
  z3950: { address: null, port: 210, database: 'town' },
};
const connectionsSection = () => screen.getByRole('region', { name: 'Connections' });

const settings = (code: string | null, extra: Partial<libraryApi.LibrarySettings> = {}): libraryApi.LibrarySettings => ({
  marc_org_code: code, catalog_accounts_enabled: false, catalog_pins_enabled: false, catalog_renewals_enabled: false,
  catalog_holds_enabled: false,
  catalog_requests_enabled: false, catalog_requests_note: null, hold_pickup_days: 7, ...extra,
});
const codeSection = () => screen.getByRole('region', { name: 'MARC organization code' });
const ACCOUNTS = 'Patron accounts';
const requestsSection = () => screen.getByRole('region', { name: ACCOUNTS });

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/settings']}>
        <Routes>
          <Route path="/organizations/:orgId/library/settings" element={<LibrarySettingsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  permissions.manage = true;
  permissions.viaLibrary = false;
  permissions.publish = false;
  discover.getDiscoverConfig.mockResolvedValue({ library_catalog_enabled: false } as never);
  discover.updateDiscoverConfig.mockResolvedValue({ library_catalog_enabled: true } as never);
  lib.getLibrarySettings.mockResolvedValue(settings(null));
  lib.getLibraryConnections.mockResolvedValue(CONNECTIONS);
  lib.getLibraryCovers.mockResolvedValue(COVERS);
  lib.getLibraryNoticeTexts.mockResolvedValue({ items: [], placeholders: {} });
});

describe('LibrarySettingsPage', () => {
  it('saves a trimmed code and says what it does', async () => {
    lib.updateLibrarySettings.mockResolvedValue(settings('XxMadT'));
    const { container } = renderPage();
    const input = await screen.findByRole('textbox', { name: 'MARC organization code' });
    expect(input).toHaveAccessibleDescription(/such as DLC, or its ISIL, such as DE-101/);
    expect(screen.getByRole('link', { name: /MARC Code List for Organizations/ }))
      .toHaveAttribute('href', 'https://www.loc.gov/marc/organizations/');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(input, { target: { value: '  XxMadT ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', { marc_org_code: 'XxMadT' }));
    expect(await within(codeSection()).findByRole('status')).toHaveTextContent('now name it as XxMadT');
    expect(input).toHaveValue('XxMadT');
  });

  it('refuses what cannot be a code, before asking the server', async () => {
    renderPage();
    const input = await screen.findByRole('textbox', { name: 'MARC organization code' });
    fireEvent.change(input, { target: { value: 'has space' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(input).toHaveAccessibleDescription(/Up to 16 characters, with no spaces/);
    expect(input).toHaveFocus();
    expect(lib.updateLibrarySettings).not.toHaveBeenCalled();
  });

  it('clears the code', async () => {
    lib.getLibrarySettings.mockResolvedValue(settings('XxMadT'));
    lib.updateLibrarySettings.mockResolvedValue(settings(null));
    renderPage();
    const input = await screen.findByDisplayValue('XxMadT');
    fireEvent.change(input, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', { marc_org_code: null }));
    expect(await within(codeSection()).findByRole('status')).toHaveTextContent('no longer carry a MARC organization code');
  });

  it('does not save the same code again', async () => {
    lib.getLibrarySettings.mockResolvedValue(settings('XxMadT'));
    renderPage();
    const input = await screen.findByDisplayValue('XxMadT');
    fireEvent.change(input, { target: { value: ' XxMadT' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await within(codeSection()).findByRole('status')).toHaveTextContent('No change to save.');
    expect(lib.updateLibrarySettings).not.toHaveBeenCalled();
  });

  it('shows a refusal from the server and keeps focus on the field', async () => {
    lib.updateLibrarySettings.mockRejectedValue(new Error('Server said no'));
    renderPage();
    const input = await screen.findByRole('textbox', { name: 'MARC organization code' });
    fireEvent.change(input, { target: { value: 'DLC' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(input).toHaveAccessibleDescription(/could not be saved/));
    expect(input).toHaveFocus();
  });

  it('is read-only without permission to manage settings', async () => {
    permissions.manage = false;
    lib.getLibrarySettings.mockResolvedValue(settings('XxMadT'));
    renderPage();
    const input = await screen.findByDisplayValue('XxMadT');
    expect(input).toHaveAttribute('readonly');
    expect(input).toHaveAccessibleDescription(/requires permission to manage the library's settings/);
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
  });

  it("is changed by a library administrator, with library.manage alone", async () => {
    permissions.viaLibrary = true;
    lib.getLibrarySettings.mockResolvedValue(settings('XxMadT'));
    renderPage();
    const input = await screen.findByDisplayValue('XxMadT');
    expect(input).not.toHaveAttribute('readonly');
  });

  it('turns on patron accounts, then what patrons may do there, with what they are told', async () => {
    lib.getLibrarySettings.mockResolvedValue(settings('DLC'));
    lib.updateLibrarySettings.mockResolvedValue(settings('DLC', {
      catalog_accounts_enabled: true, catalog_pins_enabled: true, catalog_holds_enabled: true, catalog_requests_enabled: true,
      catalog_requests_note: 'Ready next day.',
    }));
    renderPage();
    const section = await screen.findByRole('region', { name: ACCOUNTS });
    const box = await within(section).findByRole('checkbox', { name: 'Registered patrons can sign in to the public catalog' });
    expect(box).not.toBeChecked();
    const doings = within(section).getByRole('group', { name: 'What they can do there' });
    const holds = within(doings).getByRole('checkbox', { name: 'Place and cancel holds' });
    expect(holds).toBeDisabled();
    expect(holds).toHaveAccessibleDescription(/On titles the catalog shows/);
    fireEvent.click(box);
    expect(holds).toBeEnabled();
    fireEvent.click(holds);
    const pins = within(doings).getByRole('checkbox', { name: 'Sign in with their card number and PIN' });
    expect(pins).toHaveAccessibleDescription(/Five wrong PINs in a row lock it for 15 minutes/);
    fireEvent.click(pins);
    fireEvent.click(within(doings).getByRole('checkbox', { name: 'Request copies to use in the reading room' }));
    fireEvent.change(within(requestsSection()).getByLabelText('What patrons are told when they request (optional)'), {
      target: { value: '  Ready next day. ' },
    });
    expect((await checkA11y(section)).violations).toEqual([]);
    fireEvent.click(within(requestsSection()).getByRole('button', { name: 'Save catalog account settings' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', {
      catalog_accounts_enabled: true, catalog_pins_enabled: true, catalog_renewals_enabled: false, catalog_holds_enabled: true,
      catalog_requests_enabled: true, catalog_requests_note: 'Ready next day.',
    }));
    expect(await within(requestsSection()).findByRole('status')).toHaveTextContent(
      'Registered patrons can sign in to the public catalog, see their account, use a PIN, place holds and request copies.',
    );
    // The code form is untouched.
    expect(within(codeSection()).getByRole('textbox')).toHaveValue('DLC');
  });

  it('says why the request settings could not be saved', async () => {
    lib.updateLibrarySettings.mockRejectedValue(new Error('Server said no'));
    renderPage();
    fireEvent.click(await within(await screen.findByRole('region', { name: ACCOUNTS }))
      .findByRole('button', { name: 'Save catalog account settings' }));
    expect(await within(requestsSection()).findByRole('alert')).toHaveTextContent('could not be saved: Server said no');
  });

  it('shows the request settings read-only without permission', async () => {
    permissions.manage = false;
    lib.getLibrarySettings.mockResolvedValue(settings(null, {
      catalog_accounts_enabled: true, catalog_requests_enabled: true, catalog_requests_note: 'Ready',
    }));
    renderPage();
    const boxes = await within(await screen.findByRole('region', { name: ACCOUNTS })).findAllByRole('checkbox');
    expect(boxes.map((b) => (b as HTMLInputElement).checked)).toEqual([true, false, false, false, true]);
    for (const box of boxes) expect(box).toBeDisabled();
    expect(within(requestsSection()).getByRole('textbox')).toHaveAttribute('readonly');
    expect(within(requestsSection()).queryByRole('button')).not.toBeInTheDocument();
  });

  it('says when the settings cannot be loaded', async () => {
    lib.getLibrarySettings.mockRejectedValue(new Error('Network down'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('The settings could not be loaded');
  });

  describe('connections', () => {
    const writeText = vi.fn();
    beforeEach(() => {
      Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
      writeText.mockResolvedValue(undefined);
    });

    it('gives out where other library systems reach the catalog, and copies each', async () => {
      const { container } = renderPage();
      const section = await screen.findByRole('region', { name: 'Connections' });
      expect(await within(section).findByText('https://lib.example.org/api/discover/town/library/sru')).toBeInTheDocument();
      expect(within(section).getByText('https://lib.example.org/c/town/library')).toBeInTheDocument();
      expect(within(section).getByText('https://lib.example.org/api/discover/town/library/oai')).toBeInTheDocument();
      expect(within(section).getByText(/This server.s address, port/)).toHaveTextContent("This server's address, port 210");
      expect(within(section).getByText('town')).toBeInTheDocument();
      expect(within(section).queryByText(/public catalog is off/)).not.toBeInTheDocument();
      expect(lib.getLibraryConnections).toHaveBeenCalledWith('org-1');
      expect((await checkA11y(container)).violations).toEqual([]);

      fireEvent.click(within(section).getByRole('button', { name: 'Copy the SRU address' }));
      await waitFor(() => expect(writeText).toHaveBeenCalledWith('https://lib.example.org/api/discover/town/library/sru'));
      expect(await within(section).findByRole('status')).toHaveTextContent('Copied the SRU address.');
      fireEvent.click(within(section).getByRole('button', { name: 'Copy the Z39.50 database' }));
      await waitFor(() => expect(writeText).toHaveBeenLastCalledWith('town'));
    });

    it('warns while the catalog is off, gives the Z39.50 host when set, and says when copying fails', async () => {
      lib.getLibraryConnections.mockResolvedValue({
        ...CONNECTIONS, catalog_public: false, z3950: { address: 'z.example.org:2210', port: 210, database: 'town' },
      });
      writeText.mockRejectedValue(new Error('denied'));
      renderPage();
      const section = await screen.findByRole('region', { name: 'Connections' });
      expect(await within(section).findByText(/because the public catalog is off/)).toBeInTheDocument();
      expect(within(section).queryByText(/This server.s address/)).not.toBeInTheDocument();
      fireEvent.click(within(section).getByRole('button', { name: 'Copy the Z39.50 host and port' }));
      expect(await within(section).findByRole('status'))
        .toHaveTextContent('The Z39.50 host and port could not be copied: select it and copy it instead.');
      expect(writeText).toHaveBeenCalledWith('z.example.org:2210');
    });

    it('says when they could not be loaded', async () => {
      lib.getLibraryConnections.mockRejectedValue(new Error('Network down'));
      renderPage();
      expect(await within(await screen.findByRole('region', { name: 'Connections' })).findByRole('alert'))
        .toHaveTextContent('The connections could not be loaded: Network down');
      expect(connectionsSection()).toBeInTheDocument();
    });
  });

  describe('covers', () => {
    it('says how far the catalog has got, and starts a run', async () => {
      lib.startLibraryCoverRun.mockResolvedValue({ queued: true, to_check: 30 });
      const { container } = renderPage();
      const section = await screen.findByRole('region', { name: 'Covers' });
      expect(await within(section).findByText(/80 records have a cover\. 120 have an ISBN; 30 without a cover are still to look up\./))
        .toBeInTheDocument();
      expect(within(section).getByText(/Only the ISBN is sent/)).toBeInTheDocument();
      expect((await checkA11y(container)).violations).toEqual([]);
      fireEvent.click(within(section).getByRole('button', { name: 'Look up covers' }));
      await waitFor(() => expect(lib.startLibraryCoverRun).toHaveBeenCalledWith('org-1'));
      expect(await within(section).findByRole('status')).toHaveTextContent('Looking covers up in the background');
    });

    it('nothing to look up, turned off, and no permission to run', async () => {
      lib.getLibraryCovers.mockResolvedValue({ ...COVERS, to_check: 0 });
      const { unmount } = renderPage();
      const section = await screen.findByRole('region', { name: 'Covers' });
      expect(await within(section).findByRole('button', { name: 'Look up covers' })).toBeDisabled();
      unmount();
      lib.getLibraryCovers.mockResolvedValue({ ...COVERS, enabled: false });
      const off = renderPage();
      expect(await within(await screen.findByRole('region', { name: 'Covers' }))
        .findByText(/turned off on this server/)).toBeInTheDocument();
      off.unmount();
      lib.getLibraryCovers.mockResolvedValue(COVERS);
      permissions.manage = false;
      renderPage();
      const readOnly = await screen.findByRole('region', { name: 'Covers' });
      expect(await within(readOnly).findByText(/80 records have a cover/)).toBeInTheDocument();
      expect(within(readOnly).queryByRole('button', { name: 'Look up covers' })).not.toBeInTheDocument();
    });
  });
});

describe('the sign-in service', () => {
  const form = async () => {
    renderPage();
    const section = await screen.findByRole('region', { name: 'Signing in with another service' });
    return within(section).findByRole('form', { name: 'The sign-in service' });
  };

  it('is saved with its secret written, never shown, and the redirect address said', async () => {
    lib.getLibrarySettings.mockResolvedValue(settings(null, {
      catalog_accounts_enabled: true, catalog_oidc_client_secret_set: true,
      catalog_oidc_redirect_uri: 'https://lib.example.org/api/discover/town/library/patron/oidc/callback',
    }));
    lib.updateLibrarySettings.mockImplementation(async (_org, body) => settings(null, {
      catalog_accounts_enabled: true, ...body, catalog_oidc_client_secret: undefined, catalog_oidc_client_secret_set: true,
    }));
    const f = await form();
    expect(within(f).getByText(/^Give the service this redirect address:/)).toHaveTextContent(
      'https://lib.example.org/api/discover/town/library/patron/oidc/callback');
    expect(within(f).getByText('One is kept, encrypted. Enter a new one to replace it.')).toBeInTheDocument();
    expect(within(f).getByLabelText('Client secret (optional)')).toHaveValue('');
    fireEvent.click(within(f).getByRole('checkbox', { name: 'Patrons may sign in with it' }));
    fireEvent.click(within(f).getByRole('button', { name: 'Save the sign-in service' }));
    expect(await within(f).findByRole('alert')).toHaveTextContent(
      'Give the sign-in service’s address and client ID before turning it on.');
    expect(lib.updateLibrarySettings).not.toHaveBeenCalled();
    fireEvent.change(within(f).getByLabelText('Name patrons know it by'), { target: { value: 'Statewide sign-in' } });
    fireEvent.change(within(f).getByLabelText('Its issuer address'), { target: { value: ' https://login.example.gov/oauth2/default ' } });
    fireEvent.change(within(f).getByLabelText('Client ID'), { target: { value: 'madrona-library' } });
    fireEvent.change(within(f).getByLabelText('Client secret (optional)'), { target: { value: 's3cret' } });
    fireEvent.click(within(f).getByRole('button', { name: 'Save the sign-in service' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', {
      catalog_oidc_enabled: true, catalog_oidc_label: 'Statewide sign-in',
      catalog_oidc_issuer: 'https://login.example.gov/oauth2/default', catalog_oidc_client_id: 'madrona-library',
      catalog_oidc_client_secret: 's3cret',
    }));
    expect(await within(f).findByText(
      'Saved. Patrons who link their Statewide sign-in account can sign in with it.')).toBeInTheDocument();
    expect(within(f).getByLabelText('Client secret (optional)')).toHaveValue('');
  });

  it('removes the kept secret when asked, and says accounts must be on', async () => {
    lib.getLibrarySettings.mockResolvedValue(settings(null, { catalog_oidc_client_secret_set: true }));
    lib.updateLibrarySettings.mockImplementation(async (_org, body) => settings(null, { ...body }));
    const f = await form();
    expect(f).toHaveTextContent('Patron accounts must be on for this to work.');
    fireEvent.click(within(f).getByRole('checkbox', { name: 'Remove the kept secret' }));
    fireEvent.click(within(f).getByRole('button', { name: 'Save the sign-in service' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', expect.objectContaining({
      catalog_oidc_client_secret: '', catalog_oidc_enabled: false,
    })));
  });
});


describe('the public catalog switch', () => {
  const section = () => screen.getByRole('region', { name: 'Public catalog' });

  it('is first in the list of sections', async () => {
    renderPage();
    await screen.findByRole('region', { name: 'Public catalog' });
    const links = within(screen.getByRole('navigation', { name: 'Library settings' })).getAllByRole('link');
    expect(links[0]).toHaveAttribute('href', '#public-catalog');
    for (const link of links) {
      expect(document.querySelector(link.getAttribute('href')!)).toHaveAccessibleName(link.textContent!);
    }
  });

  it('publishes the catalog, for someone who may publish to the public site', async () => {
    permissions.publish = true;
    const { container } = renderPage();
    await screen.findByRole('region', { name: 'Public catalog' });
    const box = await within(section()).findByRole('checkbox', { name: 'Show the library catalog on the public site' });
    await waitFor(() => expect(box).toBeEnabled());
    expect(box).not.toBeChecked();
    fireEvent.click(box);
    await within(section()).findByText('The catalog is published.');
    expect(discover.updateDiscoverConfig).toHaveBeenCalledWith('org-1', { library_catalog_enabled: true });
    expect((await checkA11y(section())).violations).toEqual([]);
    expect(container).toBeTruthy();
  });

  it('is read-only without permission to publish', async () => {
    renderPage();
    await screen.findByRole('region', { name: 'Public catalog' });
    const box = await within(section()).findByRole('checkbox', { name: 'Show the library catalog on the public site' });
    expect(box).toBeDisabled();
    expect(within(section()).getByText('Changing this requires permission to publish to the public site.')).toBeInTheDocument();
  });

  it('says when the public site is off', async () => {
    permissions.publish = true;
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <AuthContext.Provider value={{ user: { applications: [{ key: 'library', enabled: true }] } } as never}>
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/organizations/org-1/library/settings']}>
            <Routes>
              <Route path="/organizations/:orgId/library/settings" element={<LibrarySettingsPage />} />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      </AuthContext.Provider>,
    );
    await screen.findByRole('region', { name: 'Public catalog' });
    expect(await within(section()).findByText(/public site is off/)).toBeInTheDocument();
    expect(within(section()).getByRole('link', { name: 'Applications' }))
      .toHaveAttribute('href', '/organizations/org-1/admin/applications');
  });
});
