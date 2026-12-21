import { useEffect, useState } from 'react';
import { getPasswordRules } from '../lib/api/passwordRules';
import { isPasswordRules, type PasswordRules } from '../lib/passwordRules';

// One request per page load, shared by every form that sets a password. A
// failed request is not kept, so the next form to mount asks again.
let pending: Promise<PasswordRules | null> | null = null;

function loadPasswordRules(): Promise<PasswordRules | null> {
  if (!pending) {
    // Started inside a promise, so even a synchronous throw lands in .catch.
    pending = Promise.resolve()
      .then(() => getPasswordRules())
      .then((rules) => (isPasswordRules(rules) ? rules : null))
      .catch(() => null)
      .then((rules) => {
        if (!rules) pending = null;
        return rules;
      });
  }
  return pending;
}

/**
 * The rules a new password must meet on this instance (lib/passwordRules), or
 * null until they have loaded or if they can't be. Forms then fall back to
 * FALLBACK_PASSWORD_RULES and leave the rest to the server.
 */
export function usePasswordRules(): PasswordRules | null {
  const [rules, setRules] = useState<PasswordRules | null>(null);
  useEffect(() => {
    let cancelled = false;
    loadPasswordRules().then((loaded) => {
      if (!cancelled) setRules(loaded);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  return rules;
}

/** Forget the loaded rules (tests). */
export function resetPasswordRulesCache(): void {
  pending = null;
}
