/**
 * The interlibrary loan systems Bridge passes loans to, for libraries outside
 * the group. Backend: connectors/core/ill_system.py.
 */
import type { IllSystemKind } from '../../lib/api/ill';
import { REDACTED, type PasswordChange } from './librarySystems';

export const ILL_SYSTEM_KEY = 'ill-system';

export const ILL_SYSTEM_KINDS: Record<IllSystemKind, { label: string; hint: string; url: string; urlHint: string }> = {
  iso18626: {
    label: 'ISO 18626',
    hint: 'Requests go both ways, and each side hears what the other does. Whoever runs the system can say whether it speaks ISO 18626.',
    url: 'Where it takes messages',
    urlHint: 'Its ISO 18626 address, starting https://.',
  },
  illiad: {
    label: 'ILLiad',
    hint: 'What is asked for is made a borrowing request in ILLiad, and how that is getting on is shown here.',
    url: 'ILLiad’s web address',
    urlHint: 'Starting https://. The address of its Web Platform, if that is on another.',
  },
  openurl: {
    label: 'A request form (OpenURL)',
    hint: 'For WorldShare, Tipasa or anything else whose request form takes an OpenURL. A link opens the form, filled in.',
    url: 'The form’s address',
    urlHint: 'Starting https://.',
  },
};

export interface IllSystemConfig {
  kind: IllSystemKind;
  url: string;
  symbol: string;
  user: string;
  password: string;
  api_key: string;
}

export const NEW_SYSTEM: IllSystemConfig = { kind: 'iso18626', url: '', symbol: '', user: '', password: '', api_key: '' };

/** The form, from a saved connection. Its passwords are never sent back. */
export function systemFormOf(saved: Record<string, unknown>): IllSystemConfig {
  const text = (k: string) => (saved[k] == null ? '' : String(saved[k]));
  const kind = text('kind') as IllSystemKind;
  return { ...NEW_SYSTEM, kind: kind in ILL_SYSTEM_KINDS ? kind : 'iso18626', url: text('url'), symbol: text('symbol'), user: text('user') };
}

/** What is saved: what its kind of system has, and nothing left from another. */
export function systemConfigOf(form: IllSystemConfig, password: PasswordChange, apiKey: PasswordChange): Record<string, unknown> {
  const or = (v: string) => v.trim() || null;
  const secret = (change: PasswordChange, typed: string) => (change === 'keep' ? REDACTED : change === 'set' ? typed : null);
  return {
    kind: form.kind,
    url: form.url.trim(),
    symbol: form.kind === 'iso18626' ? or(form.symbol) : null,
    user: form.kind === 'openurl' ? null : or(form.user),
    password: form.kind === 'iso18626' ? secret(password, form.password) : null,
    api_key: form.kind === 'illiad' ? secret(apiKey, form.api_key) : null,
  };
}
