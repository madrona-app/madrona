/**
 * Loan policies and circulation rules in desk words. Kept out of the .tsx
 * files so those export components only.
 */
import type { ClosedDayDue, LibraryCirculationRule, LibraryLoanPolicy, LoanPeriodUnit } from '../../lib/api/library';
import { formatNumber } from '@/lib/formatters';

export const UNIT_OPTIONS: { value: LoanPeriodUnit; one: string; many: string }[] = [
  { value: 'hours', one: 'hour', many: 'hours' },
  { value: 'days', one: 'day', many: 'days' },
  { value: 'weeks', one: 'week', many: 'weeks' },
  { value: 'months', one: 'month', many: 'months' },
];

export const CLOSED_DAY_OPTIONS: { value: ClosedDayDue; label: string; short: string }[] = [
  { value: 'next_open_day', label: 'Due at the end of the next open day', short: 'next open day' },
  { value: 'previous_open_day', label: 'Due at the end of the open day before', short: 'open day before' },
  { value: 'keep', label: 'Due as it falls, even when closed', short: 'kept on closed days' },
];

/** "3 weeks", or "Library use only". */
export function lendsFor(policy: Pick<LibraryLoanPolicy, 'loanable' | 'loan_period' | 'loan_period_unit'>): string {
  if (!policy.loanable || policy.loan_period === null || policy.loan_period_unit === null) return 'Library use only';
  const unit = UNIT_OPTIONS.find((u) => u.value === policy.loan_period_unit);
  return `${formatNumber(policy.loan_period)} ${policy.loan_period === 1 ? unit?.one : unit?.many}`;
}

/** "Renewable twice; up to 10 at once". */
export function policyTerms(policy: LibraryLoanPolicy): string {
  if (!policy.loanable) return 'Can be requested and used in the reading room, not borrowed';
  const renewals = policy.max_renewals === 0 ? 'Not renewable'
    : policy.max_renewals === 1 ? 'Renewable once'
      : `Renewable ${formatNumber(policy.max_renewals)} times`;
  const limit = policy.max_loans === null ? 'no limit on how many' : `up to ${formatNumber(policy.max_loans)} at once`;
  const closed = policy.closed_day_due === 'next_open_day' ? ''
    : `; ${CLOSED_DAY_OPTIONS.find((o) => o.value === policy.closed_day_due)?.short ?? ''}`;
  const holds = policy.holds_allowed === false ? '; no holds' : '';
  return `${renewals}; ${limit}${closed}${holds}`;
}

/** What a rule names, for its label: "Main, Stacks · Staff", or "Everything". */
export function ruleLabel(rule: LibraryCirculationRule): string {
  const parts = [rule.location, rule.patron_category, rule.loan_type, rule.material_type]
    .filter(Boolean).map((x) => x!.name);
  return parts.length ? parts.join(' · ') : 'Everything';
}

/** No rule names nothing at all: everything else is for use in the library. */
export const hasFallback = (rules: LibraryCirculationRule[]) =>
  rules.some((r) => !r.location && !r.patron_category && !r.loan_type && !r.material_type);
