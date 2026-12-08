import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import IllSystemForm from '../../components/bridge/IllSystemForm';
import NewIllSystemPage from '../../pages/bridge/NewIllSystemPage';
import * as api from '../../lib/api';
import * as illApi from '../../lib/api/ill';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { ApiError } from '../../lib/apiClient';
import type { ConnectorInstance } from '../../lib/schemas';
import { checkA11y } from '../a11y';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api')>()),
  createConnectorInstance: vi.fn(), updateConnectorInstance: vi.fn(), getConnectorDefinitions: vi.fn(),
}));
vi.mock('../../lib/api/ill', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api/ill')>()),
  tryIllSystem: vi.fn(), getIllSystems: vi.fn(),
}));

const tryIt = vi.mocked(illApi.tryIllSystem);
const update = vi.mocked(api.updateConnectorInstance);
const create = vi.mocked(api.createConnectorInstance);
const ADDRESS = 'https://here.example.org/api/ill/iso18626/s1/key';
const saved = (config: Record<string, unknown>) => ({
  connector_instance_id: 's1', organization_id: 'org', connector_definition_id: 'd1', name: 'ReShare', status: 'active', created_at: '', config,
}) as ConnectorInstance;
const ISO = saved({ kind: 'iso18626', url: 'https://far.example.org/iso18626', symbol: 'ISIL:US-GRP', user: 'us', password: '***REDACTED***' });
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const show = (what: ReactElement) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{what}</QueryClientProvider>,
);

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(usePermissionsHook.usePermissions).mockReturnValue({ hasPermission: () => true } as never);
  vi.mocked(illApi.getIllSystems).mockResolvedValue({ items: [
    { connector_instance_id: 's1', name: 'ReShare', kind: 'iso18626', is_active: true, libraries: [], address: ADDRESS, waiting: 0, failed: 0 },
  ] });
  update.mockResolvedValue(ISO);
});

describe('IllSystemForm', () => {
  it('connects a system, tried out first', async () => {
    const onSaved = vi.fn();
    create.mockRejectedValueOnce(new ApiError('Give the symbol', 422)).mockResolvedValue(ISO);
    const { container } = show(<IllSystemForm orgId="org" definitionId="d1" onSaved={onSaved} />);
    expect((await checkA11y(container)).violations).toEqual([]);
    press('Save');
    expect(screen.getByRole('alert')).toHaveTextContent('Give the connection a name');
    type('Name', 'ReShare');
    type('Where it takes messages', ' https://far.example.org/iso18626 ');
    type('Your group’s symbol', 'ISIL:US-GRP');
    tryIt.mockResolvedValueOnce({ ok: true, message: 'It answered, in ISO 18626.' });
    press('Try it');
    expect(await screen.findByText('It answered, in ISO 18626.')).toBeInTheDocument();
    expect(tryIt).toHaveBeenCalledWith('org', {
      kind: 'iso18626', url: 'https://far.example.org/iso18626', symbol: 'ISIL:US-GRP', user: null, password: null, api_key: null,
    }, undefined);
    // What was tried isn't what is there any more.
    type('Account (if it asks for one)', 'us');
    expect(screen.queryByText('It answered, in ISO 18626.')).not.toBeInTheDocument();
    press('Save');
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Give the symbol'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(ISO));
    // There's no address to give out until it is saved.
    expect(screen.queryByLabelText('Where it sends messages to you')).not.toBeInTheDocument();
  });

  it('asks of each kind what it needs, and saves nothing left from another', async () => {
    create.mockResolvedValue(ISO);
    const { container } = show(<IllSystemForm orgId="org" definitionId="d1" onSaved={vi.fn()} />);
    const config = () => create.mock.lastCall![0].config;
    type('Name', 'Other');
    type('Your group’s symbol', 'ISIL:US-GRP');
    type('Security code (if it asks for one)', 'code');
    type('How it is reached', 'illiad');
    type('ILLiad’s web address', 'https://illiad.example.edu');
    type('ILLiad user', 'group');
    type('API key', 'key');
    expect((await checkA11y(container)).violations).toEqual([]);
    press('Save');
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(config()).toEqual({ kind: 'illiad', url: 'https://illiad.example.edu', symbol: null, user: 'group', password: null, api_key: 'key' });
    type('How it is reached', 'openurl');
    expect(screen.getByLabelText('The form’s address')).toHaveValue('https://illiad.example.edu');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).not.toHaveAttribute('aria-disabled'));
    press('Save');
    await waitFor(() => expect(create).toHaveBeenCalledTimes(2));
    expect(config()).toEqual({ kind: 'openurl', url: 'https://illiad.example.edu', symbol: null, user: null, password: null, api_key: null });
  });

  it('keeps a saved password, changes it or removes it', async () => {
    const onSaved = vi.fn();
    show(<IllSystemForm orgId="org" definitionId="d1" instance={ISO} onSaved={onSaved} />);
    const password = () => (update.mock.lastCall![1].config as Record<string, unknown>).password;
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(password()).toBe('***REDACTED***');
    fireEvent.click(screen.getByLabelText('Remove the saved security code'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(2));
    expect(password()).toBeNull();
    type('Security code (if it asks for one)', 'another');
    fireEvent.click(screen.getByLabelText('Use this system'));
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(3));
    expect(password()).toBe('another');
    expect(update.mock.lastCall![1].status).toBe('disabled');
  });

  it('keeps a saved API key', async () => {
    const onSaved = vi.fn();
    show(<IllSystemForm orgId="org" definitionId="d1" onSaved={onSaved}
      instance={saved({ kind: 'illiad', url: 'https://illiad.example.edu', user: 'group', api_key: '***REDACTED***' })} />);
    expect(screen.getByLabelText('API key')).toHaveAccessibleDescription('One is saved. Leave this empty to keep it.');
    press('Save');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(update.mock.lastCall![1].config).toMatchObject({ api_key: '***REDACTED***', password: null });
  });

  it('gives the address the other system sends to', async () => {
    const write = vi.fn().mockRejectedValueOnce(new Error('no')).mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: write } });
    const { container } = show(<IllSystemForm orgId="org" definitionId="d1" instance={ISO} onSaved={vi.fn()} />);
    expect(await screen.findByLabelText('Where it sends messages to you')).toHaveValue(ADDRESS);
    expect((await checkA11y(container)).violations).toEqual([]);
    press('Copy');
    expect(await screen.findByText(/couldn’t be copied/)).toBeInTheDocument();
    press('Copy');
    expect(await screen.findByText('Copied')).toBeInTheDocument();
    expect(write).toHaveBeenLastCalledWith(ADDRESS);
    vi.unstubAllGlobals();
  });

  it('says what went wrong when it is tried', async () => {
    tryIt.mockResolvedValueOnce({ ok: false, message: 'It couldn’t be reached.' }).mockRejectedValueOnce(new Error('No network'));
    // Whoever can't see the group's systems isn't given the address.
    vi.mocked(illApi.getIllSystems).mockRejectedValue(new ApiError('No', 403));
    show(<IllSystemForm orgId="org" definitionId="d1" instance={ISO} onSaved={vi.fn()} />);
    press('Try it');
    expect(await screen.findByText('It couldn’t be reached.')).toBeInTheDocument();
    expect(tryIt.mock.lastCall![2]).toBe('s1');
    press('Try it');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByLabelText('Where it sends messages to you')).not.toBeInTheDocument();
  });

  it('is only seen by those who can’t change it', () => {
    show(<IllSystemForm orgId="org" definitionId="d1" instance={ISO} canEdit={false} onSaved={vi.fn()} />);
    expect(screen.getByLabelText('Name')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
  });
});

describe('NewIllSystemPage', () => {
  function Where() {
    return <output data-testid="where">{useLocation().pathname}</output>;
  }
  const open = () => show(
    <MemoryRouter initialEntries={['/organizations/org/bridge/setup/connectors/new/ill-system']}>
      <Routes>
        <Route path="/organizations/:orgId/bridge/setup/connectors/new/ill-system" element={<NewIllSystemPage />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
  const where = async () => (await screen.findByTestId('where')).textContent;
  const DEFINITION = [{ key: 'ill-system', connector_definition_id: 'd1' }] as never;

  it('goes on to the address to give out, if there is one', async () => {
    vi.mocked(api.getConnectorDefinitions).mockResolvedValue(DEFINITION);
    create.mockResolvedValue(ISO);
    open();
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'ReShare' } });
    press('Save');
    expect(await where()).toBe('/organizations/org/bridge/setup/connectors/s1');
  });

  it('goes back to the connections, if there isn’t or it isn’t wanted', async () => {
    vi.mocked(api.getConnectorDefinitions).mockResolvedValue(DEFINITION);
    open();
    await screen.findByLabelText('Name');
    press('Cancel');
    expect(await where()).toBe('/organizations/org/bridge/setup/connectors');
  });

  it('says when the connector isn’t there', async () => {
    vi.mocked(api.getConnectorDefinitions).mockResolvedValue([]);
    open();
    expect(await screen.findByRole('alert')).toHaveTextContent('isn’t installed here');
  });
});
