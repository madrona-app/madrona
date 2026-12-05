/**
 * The staff sign-in page with an organization's single sign-on: it asks
 * which one an email uses, offers it, hides the password where it's
 * required, and says what came back from the service.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import SignInPage from '../../pages/auth/SignInPage';
import * as apiClient from '../../lib/apiClient';
import * as useAuthModule from '../../hooks/useAuth';
import { checkA11y } from '../a11y';

vi.mock('../../lib/apiClient', () => ({
  API_BASE_URL: '/api',
  apiFetch: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    code?: string;
    details?: Record<string, unknown>;
    constructor(message: string, status: number, code?: string, details?: Record<string, unknown>) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
      this.code = code;
      this.details = details;
    }
  },
}));
vi.mock('../../hooks/useAuth', () => ({ useAuth: vi.fn() }));
vi.mock('../../hooks/useInstallRedirect', () => ({ useInstallRedirect: vi.fn() }));
const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return { ...actual, useNavigate: () => mockNavigate };
});

const mockApiFetch = vi.mocked(apiClient.apiFetch);
const MockApiError = apiClient.ApiError as unknown as new (
  message: string, status: number, code?: string, details?: Record<string, unknown>,
) => Error;

type Hint = { org_slug: string; label: string; required: boolean } | null;

function serve(hint: Hint, login?: () => unknown) {
  const calls: string[] = [];
  mockApiFetch.mockImplementation(async (path: string) => {
    calls.push(path);
    if (path === '/auth/sso/discover') return { sso: hint };
    if (path === '/auth/login') return login ? login() : {};
    return {};
  });
  return calls;
}

function renderAt(url = '/sign-in') {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <SignInPage />
    </MemoryRouter>,
  );
}

function enterEmail(value: string) {
  const email = screen.getByLabelText(/email address/i);
  fireEvent.change(email, { target: { value } });
  fireEvent.blur(email);
}

describe('SignInPage with single sign-on', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuthModule.useAuth).mockReturnValue({
      isAuthenticated: false, isLoading: false, user: null, activeOrganizationId: null,
      refreshMe: vi.fn().mockResolvedValue(undefined),
    } as never);
  });

  it('offers the organization’s single sign-on beside the password', async () => {
    const calls = serve({ org_slug: 'a-lib', label: 'A sign-in', required: false });
    const { container } = renderAt();
    enterEmail('ada@a.example.org');
    const link = await screen.findByRole('link', { name: 'Sign in with A sign-in' });
    expect(link).toHaveAttribute('href', '/api/auth/sso/a-lib/start');
    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();
    expect(screen.getByText('Or sign in with your password.')).toBeInTheDocument();
    expect(calls).toEqual(['/auth/sso/discover']);
    expect(mockApiFetch).toHaveBeenCalledWith('/auth/sso/discover', expect.objectContaining({
      method: 'POST', body: JSON.stringify({ email: 'ada@a.example.org' }),
    }));
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('asks once per email, and forgets the answer when the email changes', async () => {
    const calls = serve({ org_slug: 'a-lib', label: 'A sign-in', required: false });
    renderAt();
    enterEmail('ada@a.example.org');
    await screen.findByRole('link', { name: 'Sign in with A sign-in' });
    fireEvent.blur(screen.getByLabelText(/email address/i));
    expect(calls).toEqual(['/auth/sso/discover']);
    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: 'ada@elsewhere.org' } });
    expect(screen.queryByRole('link', { name: /sign in with/i })).not.toBeInTheDocument();
  });

  it('where it is required, hides the password and never sends one', async () => {
    const calls = serve({ org_slug: 'a-lib', label: 'A sign-in', required: true });
    const { container } = renderAt('/sign-in?redirect=/organizations/o-1/collections');
    enterEmail('ada@a.example.org');
    const link = await screen.findByRole('link', { name: 'Sign in with A sign-in' });
    expect(link).toHaveAttribute('href', '/api/auth/sso/a-lib/start?return=%2Forganizations%2Fo-1%2Fcollections');
    expect(screen.queryByLabelText(/^password$/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^sign in$/i })).not.toBeInTheDocument();
    expect(screen.getByText('Your organization signs its staff in with A sign-in.')).toBeInTheDocument();
    fireEvent.submit(screen.getByLabelText(/email address/i).closest('form')!);
    expect(calls).toEqual(['/auth/sso/discover']);
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('when the server refuses the password for single sign-on, offers it instead', async () => {
    serve(null, () => {
      throw new MockApiError('Sign in with A sign-in.', 403, 'sso_required', { org_slug: 'a-lib', label: 'A sign-in' });
    });
    renderAt();
    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: 'ada@a.example.org' } });
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: 'secret' } });
    fireEvent.click(screen.getByRole('button', { name: /^sign in$/i }));
    expect(await screen.findByRole('link', { name: 'Sign in with A sign-in' })).toBeInTheDocument();
    expect(screen.queryByLabelText(/^password$/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('a failed lookup leaves the password', async () => {
    mockApiFetch.mockRejectedValue(new Error('offline'));
    renderAt();
    enterEmail('ada@a.example.org');
    await waitFor(() => expect(mockApiFetch).toHaveBeenCalled());
    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /sign in with/i })).not.toBeInTheDocument();
  });

  it('says why the service didn’t sign someone in', async () => {
    serve(null);
    const { container } = renderAt('/sign-in?sso_error=not_invited');
    expect(screen.getByText(/isn’t one Madrona knows/)).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('an unknown reason still says something', () => {
    serve(null);
    renderAt('/sign-in?sso_error=something_new');
    expect(screen.getByText(/didn’t work\. Please try again/)).toBeInTheDocument();
  });

  it('says when an administrator has the request', () => {
    serve(null);
    renderAt('/sign-in?sso=pending&org=A%20Library');
    expect(screen.getByText(/your request to join A Library is waiting for an administrator/)).toBeInTheDocument();
  });

  it('signed in already, says signing in again didn’t work and goes back on request', async () => {
    serve(null);
    vi.mocked(useAuthModule.useAuth).mockReturnValue({
      isAuthenticated: true, isLoading: false, user: { email: 'ada@a.example.org' }, activeOrganizationId: 'o-1',
      refreshMe: vi.fn(),
    } as never);
    const { container } = renderAt('/sign-in?sso_error=other_person&redirect=/organizations/o-1/admin/users');
    expect(screen.getByRole('heading', { name: 'Signing in again didn’t work' })).toBeInTheDocument();
    expect(screen.getByText(/You signed in again as someone else/)).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Go back' }));
    expect(mockNavigate).toHaveBeenCalledWith('/organizations/o-1/admin/users', { replace: true });
    expect((await checkA11y(container)).violations).toEqual([]);
  });
});
