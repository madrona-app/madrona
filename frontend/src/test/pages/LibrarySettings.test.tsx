import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibrarySettingsPage from '../../pages/library/LibrarySettingsPage';
import * as libraryApi from '../../lib/api/library';
import { checkA11y } from '../a11y';

const permissions = { manage: true };
vi.mock('../../hooks/usePermissions', () => ({
  usePermissions: () => ({ hasPermission: (key: string) => key === 'org.manage_settings' && permissions.manage }),
}));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return { ...actual, getLibrarySettings: vi.fn(), updateLibrarySettings: vi.fn() };
});
const lib = vi.mocked(libraryApi);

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
  lib.getLibrarySettings.mockResolvedValue({ marc_org_code: null });
});

describe('LibrarySettingsPage', () => {
  it('saves a trimmed code and says what it does', async () => {
    lib.updateLibrarySettings.mockResolvedValue({ marc_org_code: 'XxMadT' });
    const { container } = renderPage();
    const input = await screen.findByRole('textbox', { name: 'MARC organization code' });
    expect(input).toHaveAccessibleDescription(/such as DLC, or its ISIL, such as DE-101/);
    expect(screen.getByRole('link', { name: /MARC Code List for Organizations/ }))
      .toHaveAttribute('href', 'https://www.loc.gov/marc/organizations/');
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.change(input, { target: { value: '  XxMadT ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', { marc_org_code: 'XxMadT' }));
    expect(await screen.findByRole('status')).toHaveTextContent('now name it as XxMadT');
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
    lib.getLibrarySettings.mockResolvedValue({ marc_org_code: 'XxMadT' });
    lib.updateLibrarySettings.mockResolvedValue({ marc_org_code: null });
    renderPage();
    const input = await screen.findByDisplayValue('XxMadT');
    fireEvent.change(input, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(lib.updateLibrarySettings).toHaveBeenCalledWith('org-1', { marc_org_code: null }));
    expect(await screen.findByRole('status')).toHaveTextContent('no longer carry a MARC organization code');
  });

  it('does not save the same code again', async () => {
    lib.getLibrarySettings.mockResolvedValue({ marc_org_code: 'XxMadT' });
    renderPage();
    const input = await screen.findByDisplayValue('XxMadT');
    fireEvent.change(input, { target: { value: ' XxMadT' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('status')).toHaveTextContent('No change to save.');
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
    lib.getLibrarySettings.mockResolvedValue({ marc_org_code: 'XxMadT' });
    renderPage();
    const input = await screen.findByDisplayValue('XxMadT');
    expect(input).toHaveAttribute('readonly');
    expect(input).toHaveAccessibleDescription(/requires permission to manage organization settings/);
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
  });

  it('says when the settings cannot be loaded', async () => {
    lib.getLibrarySettings.mockRejectedValue(new Error('Network down'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('The settings could not be loaded');
  });
});
