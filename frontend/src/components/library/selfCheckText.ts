import type { LibrarySelfCheckAccount } from '../../lib/api/library';

/** What a self-check account may do, in a few words. */
export function doingsText(a: Pick<LibrarySelfCheckAccount, 'may_lend' | 'may_take_returns' | 'may_take_payments'>): string {
  const parts = [a.may_lend && 'lends and renews', a.may_take_returns && 'takes returns', a.may_take_payments && 'takes payments']
    .filter(Boolean) as string[];
  if (parts.length === 0) return 'Checks patrons only';
  const text = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
  return text.charAt(0).toUpperCase() + text.slice(1);
}
