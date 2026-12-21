import { describe, it, expect } from 'vitest';
import {
  FALLBACK_PASSWORD_RULES,
  isPasswordRules,
  passwordProblems,
  passwordRuleError,
} from '../../lib/passwordRules';
import { HOSTED_PASSWORD_RULES, HOSTED_REFUSAL_OF_PASSWORD123 } from '../fixtures/passwordRules';

// The wording here matches backend/app/services/password_rules.py, so the page
// and the server refuse a password in the same words.

describe('password rules', () => {
  it('without the server rule, asks only for 8 characters', () => {
    expect(passwordRuleError('seven77', FALLBACK_PASSWORD_RULES)).toBe(
      'This password is too short. Passwords need at least 8 characters.',
    );
    expect(passwordRuleError('eight888', FALLBACK_PASSWORD_RULES)).toBeNull();
  });

  it('names everything the password lacks, then the rule', () => {
    expect(passwordRuleError('password123', HOSTED_PASSWORD_RULES)).toBe(HOSTED_REFUSAL_OF_PASSWORD123);
    expect(passwordProblems('ABCDEFGHIJK1!', HOSTED_PASSWORD_RULES)).toEqual(['has no lowercase letter']);
    expect(passwordProblems('abcdefghijkl', HOSTED_PASSWORD_RULES)).toEqual([
      'has no uppercase letter',
      'has no number',
      'has no symbol',
    ]);
    expect(passwordRuleError('Long-enough-pw-42', HOSTED_PASSWORD_RULES)).toBeNull();
  });

  it.each(Array.from('^$*.[]{}()?"!@#%&/\\,><\':;|_~`=+-'))('counts %s as a symbol', (symbol) => {
    expect(passwordProblems(`Abcdefghijk1${symbol}`, HOSTED_PASSWORD_RULES)).toEqual([]);
  });

  it('counts a space as a symbol only inside the password', () => {
    expect(passwordProblems('Abcdef ghijk1', HOSTED_PASSWORD_RULES)).toEqual([]);
    expect(passwordProblems('Abcdefghijk1 ', HOSTED_PASSWORD_RULES)).toContain('has no symbol');
    expect(passwordProblems(' Abcdefghijk1', HOSTED_PASSWORD_RULES)).toContain('has no symbol');
  });

  it("accepts only the server's shape", () => {
    expect(isPasswordRules(HOSTED_PASSWORD_RULES)).toBe(true);
    expect(isPasswordRules({ ...HOSTED_PASSWORD_RULES, min_length: '12' })).toBe(false);
    expect(isPasswordRules({ install_required: true })).toBe(false);
    expect(isPasswordRules(null)).toBe(false);
  });
});
