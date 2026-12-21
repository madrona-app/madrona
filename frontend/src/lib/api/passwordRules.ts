import { apiFetch } from '../apiClient';
import type { PasswordRules } from '../passwordRules';

/** The rules a new password must meet on this instance. Public: used signed out. */
export function getPasswordRules(): Promise<PasswordRules> {
  return apiFetch<PasswordRules>('/auth/password-rules');
}
