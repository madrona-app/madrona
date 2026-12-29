/**
 * What people did, as the audit log records it (backend/app/services/audit_service.py),
 * in words.
 */
export interface AuditLog {
  audit_log_id: string;
  organization_id: string | null;
  organization_name?: string | null;
  acting_user_id: string | null;
  acting_user_email?: string | null;
  target_user_id: string | null;
  target_user_email?: string | null;
  action: string;
  details: Record<string, unknown> | null;
  created_at: string;
}

export const ACTION_LABELS: Record<string, string> = {
  'user.invited': 'Invited',
  'user.role_changed': 'Role changed',
  'user.deactivated': 'Access ended',
  'user.reactivated': 'Access given back',
  'auth.login_success': 'Signed in',
  'auth.login_failure': 'Sign-in failed',
  'auth.mfa_challenge_success': 'Second step passed',
  'auth.mfa_challenge_failure': 'Second step failed',
  'mfa.enrollment_started': 'Second step set-up started',
  'mfa.enrollment_completed': 'Second step set up',
  'ops.user_created': 'Person added from the command line',
  'ops.password_reset': 'Password reset from the command line',
  'ops.role_assigned': 'Role set from the command line',
  'ops.mfa_reset': 'Second step reset from the command line',
};

const REASONS: Record<string, string> = {
  invalid_credentials: 'wrong email or password',
  user_not_confirmed: 'invitation not accepted yet',
  rate_limited: 'too many tries',
  invalid_code: 'wrong code',
  expired_session: 'took too long',
};

function text(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

/** "account_locked" → "account locked", for a word that has no better one. */
export function spaced(value: string): string {
  return value.replace(/[._]/g, ' ');
}

export function actionLabel(action: string): string {
  const words = ACTION_LABELS[action] ?? spaced(action);
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function whoDid(log: AuditLog): string {
  if (log.acting_user_email) return log.acting_user_email;
  // Someone who failed to sign in, or a script on the server.
  return text(log.details?.email) || (log.action.startsWith('ops.') ? 'Command line' : 'Unknown');
}

export function whatHappened(log: AuditLog): string {
  const d = log.details ?? {};
  const target = log.target_user_email || text(d.email);
  const role = (which: string) => text(d[`${which}_display_name`]) || text(d[`${which}_key`]) || text(d[which]);
  switch (log.action) {
    case 'user.invited':
      return [target, role('role') && `as ${role('role')}`].filter(Boolean).join(' ');
    case 'user.role_changed':
      return `${target}${target && ': '}${role('old_role') || 'no role'} → ${role('new_role') || 'no role'}`;
    case 'auth.login_failure':
    case 'auth.mfa_challenge_failure': {
      const reason = text(d.reason);
      return reason && (REASONS[reason] ?? spaced(reason));
    }
    default:
      return target && target !== whoDid(log) ? target : '';
  }
}
