import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { deferred } from '../utils/deferred';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import ResetPasswordPage from '../../pages/auth/ResetPasswordPage';
import * as apiClient from '../../lib/apiClient';
import { HOSTED_PASSWORD_RULES, HOSTED_REFUSAL_OF_PASSWORD123 } from '../fixtures/passwordRules';

// Mock the apiClient module
vi.mock('../../lib/apiClient', () => ({
  apiFetch: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    statusText: string;
    constructor(status: number, statusText: string, message: string) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
      this.statusText = statusText;
    }
  },
}));

// The password rule comes from the server; undefined is "not loaded yet", so
// the pages fall back to 8 characters. Tests of the server's rule set one.
const { usePasswordRulesMock } = vi.hoisted(() => ({ usePasswordRulesMock: vi.fn() }));
vi.mock('../../hooks/usePasswordRules', () => ({ usePasswordRules: usePasswordRulesMock }));

// Mock useNavigate
const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

const mockApiFetch = vi.mocked(apiClient.apiFetch);
const MockApiError = apiClient.ApiError;

function renderResetPasswordPage(token?: string) {
  const url = token ? `/reset-password?token=${token}` : '/reset-password';
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/reset-password" element={<ResetPasswordPage />} />
      </Routes>
    </MemoryRouter>
  );
}

describe('ResetPasswordPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    usePasswordRulesMock.mockReset();
  });

  describe('no token', () => {
    it('redirects to forgot password when no token', () => {
      renderResetPasswordPage();
      expect(mockNavigate).toHaveBeenCalledWith('/forgot-password', { replace: true });
    });

    it('renders nothing when no token', () => {
      const { container } = renderResetPasswordPage();
      expect(container.firstChild).toBeNull();
    });
  });

  describe('with token - form rendering', () => {
    it('renders form with token', () => {
      renderResetPasswordPage('valid-token');
      expect(screen.getByText('Set new password')).toBeInTheDocument();
    });

    it('renders new password input', () => {
      renderResetPasswordPage('valid-token');
      expect(screen.getByLabelText('New password')).toBeInTheDocument();
    });

    it('renders confirm password input', () => {
      renderResetPasswordPage('valid-token');
      expect(screen.getByLabelText('Confirm new password')).toBeInTheDocument();
    });

    it('renders submit button', () => {
      renderResetPasswordPage('valid-token');
      expect(screen.getByRole('button', { name: /reset password/i })).toBeInTheDocument();
    });

    it('renders sign in link', () => {
      renderResetPasswordPage('valid-token');
      expect(screen.getByRole('link', { name: /back to sign in/i })).toBeInTheDocument();
    });
  });

  describe('form validation', () => {
    it('shows error when password is too short', async () => {
      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'short' } });
      fireEvent.change(confirmInput, { target: { value: 'short' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(
          screen.getByText('This password is too short. Passwords need at least 8 characters.'),
        ).toBeInTheDocument();
      });
      expect(mockApiFetch).not.toHaveBeenCalled();
    });

    it("shows the server's rule under the field and refuses a password that breaks it", async () => {
      usePasswordRulesMock.mockReturnValue(HOSTED_PASSWORD_RULES);
      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const hint = screen.getByText(HOSTED_PASSWORD_RULES.description);
      expect(passwordInput).toHaveAttribute('aria-describedby', hint.id);

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(screen.getByLabelText('Confirm new password'), { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      expect(await screen.findByText(HOSTED_REFUSAL_OF_PASSWORD123)).toBeInTheDocument();
      expect(mockApiFetch).not.toHaveBeenCalled();
    });

    it('shows no rule hint until the rule has loaded', () => {
      renderResetPasswordPage('valid-token');
      expect(screen.getByLabelText('New password')).not.toHaveAttribute('aria-describedby');
    });

    it('shows error when passwords do not match', async () => {
      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'different123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByText(/passwords do not match/i)).toBeInTheDocument();
      });
    });
  });

  describe('form submission', () => {
    it('calls API with token and password', async () => {
      mockApiFetch.mockResolvedValue({ success: true });

      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'newpassword123' } });
      fireEvent.change(confirmInput, { target: { value: 'newpassword123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(mockApiFetch).toHaveBeenCalledWith(
          '/auth/password-reset/confirm',
          expect.objectContaining({
            method: 'POST',
            body: JSON.stringify({ token: 'valid-token', password: 'newpassword123' }),
          })
        );
      });
    });

    it('shows loading state while submitting', async () => {
      const request = deferred();
      mockApiFetch.mockReturnValue(request.promise);

      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      expect(screen.getByRole('button', { name: /resetting password/i })).toBeInTheDocument();

      // Settle the request before the test ends (see test/utils/deferred).
      await act(async () => request.resolve({ success: true }));
      await waitFor(() =>
        expect(screen.queryByRole('button', { name: /resetting password/i })).not.toBeInTheDocument()
      );
    });

    it('shows success message after successful reset', async () => {
      mockApiFetch.mockResolvedValue({ success: true });

      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByText(/password has been successfully reset/i)).toBeInTheDocument();
      });
    });

    it('shows sign in link in success state', async () => {
      mockApiFetch.mockResolvedValue({ success: true });

      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByRole('link', { name: /sign in/i })).toBeInTheDocument();
      });
    });
  });

  describe('error handling', () => {
    it('shows error for expired token (404)', async () => {
      mockApiFetch.mockRejectedValue(new MockApiError(404, 'Not Found', 'Token not found'));

      renderResetPasswordPage('expired-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByText(/invalid or has expired/i)).toBeInTheDocument();
      });
    });

    it("shows the server's refusal of the password as it wrote it, and keeps the form", async () => {
      // The sign-in service can be stricter than the rule the page knows.
      const refused = new MockApiError(
        400, 'Bad Request',
        "The sign-in service didn't accept this password (Password not long enough). " +
          'Passwords need at least 12 characters.',
      );
      Object.assign(refused, { code: 'password_rules' });
      mockApiFetch.mockRejectedValue(refused);

      renderResetPasswordPage('valid-token');
      fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'password123' } });
      fireEvent.change(screen.getByLabelText('Confirm new password'), { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      expect(
        await screen.findByText(/didn't accept this password \(Password not long enough\)/),
      ).toBeInTheDocument();
      expect(screen.getByLabelText('New password')).toBeInTheDocument();
    });

    it('shows error for already used token (400)', async () => {
      mockApiFetch.mockRejectedValue(
        new MockApiError(400, 'Bad Request', 'Token has already been used')
      );

      renderResetPasswordPage('used-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByText(/already been used/i)).toBeInTheDocument();
      });
    });

    it('shows invalid/expired error message for expired tokens', async () => {
      mockApiFetch.mockRejectedValue(new MockApiError(404, 'Not Found', 'Token not found'));

      renderResetPasswordPage('expired-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByText(/invalid or has expired/i)).toBeInTheDocument();
      });
    });

    it('shows generic error for server errors', async () => {
      mockApiFetch.mockRejectedValue(new MockApiError(500, 'Server Error', 'Internal error'));

      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByText(/something went wrong/i)).toBeInTheDocument();
      });
    });

    it('shows generic error for network errors', async () => {
      mockApiFetch.mockRejectedValue(new Error('Network error'));

      renderResetPasswordPage('valid-token');

      const passwordInput = screen.getByLabelText('New password');
      const confirmInput = screen.getByLabelText('Confirm new password');

      fireEvent.change(passwordInput, { target: { value: 'password123' } });
      fireEvent.change(confirmInput, { target: { value: 'password123' } });
      fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

      await waitFor(() => {
        expect(screen.getByText(/something went wrong/i)).toBeInTheDocument();
      });
    });
  });
});
