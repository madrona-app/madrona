/**
 * The rules a new password must meet, and checking a password against them.
 *
 * The server says what the rule is (GET /api/auth/password-rules, loaded by
 * hooks/usePasswordRules): with local sign-in, at least 8 characters; with
 * Amazon Cognito, the user pool's password policy, which Cognito applies to
 * every password whatever the page says. The wording matches
 * backend/app/services/password_rules.py, so the page and the server refuse a
 * password in the same words. The server checks again either way.
 */

export interface PasswordRules {
  min_length: number;
  require_lowercase: boolean;
  require_uppercase: boolean;
  require_number: boolean;
  require_symbol: boolean;
  /** The rule in one sentence, e.g. "At least 12 characters, including a number." */
  description: string;
}

/**
 * Used until the server's rule has loaded, or if it can't be: the least any
 * instance requires.
 */
export const FALLBACK_PASSWORD_RULES: PasswordRules = {
  min_length: 8,
  require_lowercase: false,
  require_uppercase: false,
  require_number: false,
  require_symbol: false,
  description: 'At least 8 characters.',
};

// The characters Cognito counts as symbols. A space counts too, but not at the
// start or end of a password.
const COGNITO_SYMBOLS = new Set('^$*.[]{}()?"!@#%&/\\,><\':;|_~`=+-');

export function isPasswordRules(value: unknown): value is PasswordRules {
  if (!value || typeof value !== 'object') return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.min_length === 'number' &&
    typeof v.require_lowercase === 'boolean' &&
    typeof v.require_uppercase === 'boolean' &&
    typeof v.require_number === 'boolean' &&
    typeof v.require_symbol === 'boolean' &&
    typeof v.description === 'string'
  );
}

function join(parts: string[]): string {
  if (parts.length <= 1) return parts.join('');
  return `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}

function hasSymbol(password: string): boolean {
  for (const c of password) {
    if (COGNITO_SYMBOLS.has(c)) return true;
  }
  return password.replace(/^ +| +$/g, '').includes(' ');
}

/** What the password lacks, in words that finish "This password …". Empty when it meets the rules. */
export function passwordProblems(password: string, rules: PasswordRules): string[] {
  const problems: string[] = [];
  if (password.length < rules.min_length) problems.push('is too short');
  if (rules.require_uppercase && !/[A-Z]/.test(password)) problems.push('has no uppercase letter');
  if (rules.require_lowercase && !/[a-z]/.test(password)) problems.push('has no lowercase letter');
  if (rules.require_number && !/[0-9]/.test(password)) problems.push('has no number');
  if (rules.require_symbol && !hasSymbol(password)) problems.push('has no symbol');
  return problems;
}

function rulePhrase(rules: PasswordRules): string {
  const kinds: string[] = [];
  if (rules.require_uppercase) kinds.push('an uppercase letter');
  if (rules.require_lowercase) kinds.push('a lowercase letter');
  if (rules.require_number) kinds.push('a number');
  if (rules.require_symbol) kinds.push('a symbol');
  const phrase = `at least ${rules.min_length} characters`;
  return kinds.length ? `${phrase}, including ${join(kinds)}` : phrase;
}

/**
 * Why the password would be refused, as the server would say it, or null when
 * it meets the rules.
 */
export function passwordRuleError(password: string, rules: PasswordRules): string | null {
  const problems = passwordProblems(password, rules);
  if (!problems.length) return null;
  return `This password ${join(problems)}. Passwords need ${rulePhrase(rules)}.`;
}
