import type { PasswordRules } from '../../lib/passwordRules';

/** A strict rule, as a hosted Cognito pool might have. */
export const HOSTED_PASSWORD_RULES: PasswordRules = {
  min_length: 12,
  require_lowercase: true,
  require_uppercase: true,
  require_number: true,
  require_symbol: true,
  description:
    'At least 12 characters, including an uppercase letter, a lowercase letter, a number and a symbol.',
};

/** What the pages say when "password123" meets HOSTED_PASSWORD_RULES. */
export const HOSTED_REFUSAL_OF_PASSWORD123 =
  'This password is too short, has no uppercase letter and has no symbol. Passwords need ' +
  'at least 12 characters, including an uppercase letter, a lowercase letter, a number and a symbol.';
