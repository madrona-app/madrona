/**
 * How fines and charges are said on the staff pages and in the public
 * catalog: money in the library's currency, overdue time, what a fine policy
 * charges. Kept out of the .tsx files so those export components only.
 */
import type { FineUnit, LibraryCharge, LibraryFinePolicy, LibraryLoanFine } from '../../lib/api/library';

/** "£1.25", "$1,234.50": money as the API sends it (text, to the cent) in
 * the library's currency, written the reader's way. */
export function formatMoney(amount: string | number | null | undefined, currency: string): string {
  if (amount == null || amount === '') return '—';
  const value = typeof amount === 'number' ? amount : Number(amount);
  if (!Number.isFinite(value)) return String(amount);
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency }).format(value);
  } catch {
    // A code the browser doesn't know.
    return `${value.toFixed(2)} ${currency}`;
  }
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

/** "5 days overdue", "1 hour overdue". */
export function overdueText(units: number, unit: FineUnit): string {
  return `${plural(units, unit)} overdue`;
}

/** "£0.25 a day, after 2 days' grace, at most £5.00 a loan; closed days not counted". */
export function finePolicySummary(p: LibraryFinePolicy, currency: string): string {
  const per = p.overdue_fine_unit === 'hour' ? 'an hour' : 'a day';
  const parts = [`${formatMoney(p.overdue_fine, currency)} ${per}`];
  if (p.grace_period > 0) parts.push(`none if back within ${plural(p.grace_period, p.overdue_fine_unit)}`);
  if (p.max_overdue_fine) parts.push(`at most ${formatMoney(p.max_overdue_fine, currency)} a loan`);
  parts.push(p.count_closed_days ? 'closed days counted' : 'closed days not counted');
  return parts.join('; ');
}

/** Money typed by staff: "2.5", "£2.50", "1,234.50": digits with at most
 * one point, to the cent, more than nothing. Returns the text to send
 * ("2.50"), or null when it isn't money. */
export function parseMoney(text: string): string | null {
  // Drop a currency sign in front (never a minus) and thousands commas.
  const cleaned = text.trim().replace(/^[^\d.-]+/, '').replace(/,/g, '');
  if (!/^\d+(\.\d{1,2})?$/.test(cleaned) && !/^\.\d{1,2}$/.test(cleaned)) return null;
  const value = Number(cleaned);
  if (!Number.isFinite(value) || value <= 0) return null;
  return value.toFixed(2);
}

/** What a payment or waiver did: "Paid £2.00. They owe £1.25." */
export function batchSummary(kind: 'payment' | 'waiver' | 'cancellation', amount: string, balance: string,
  currency: string): string {
  const done = kind === 'payment' ? 'Paid' : kind === 'waiver' ? 'Waived' : 'Cancelled';
  const owed = Number(balance) > 0 ? `They owe ${formatMoney(balance, currency)}.` : 'They owe nothing now.';
  return `${done} ${formatMoney(amount, currency)}. ${owed}`;
}

/** "Overdue fine: 5 days overdue", "Charge: Replacement card". */
export const chargeName = (c: Pick<LibraryCharge, 'kind_label' | 'description'>) =>
  (c.description ? `${c.kind_label}: ${c.description}` : c.kind_label);

/** "Field guide, copy 1". */
export const chargeAbout = (c: Pick<LibraryCharge, 'title' | 'item_label'>) =>
  [c.title, c.item_label].filter(Boolean).join(', ');

/** A fine just charged at check-in or renewal: "Fined £1.25 for 5 days overdue." */
export const finedText = (f: LibraryLoanFine) => `Fined ${formatMoney(f.amount, f.currency)} for ${overdueText(f.units, f.unit)}.`;

/** An open overdue loan: "£0.75 if back now (3 days)", or "No fine yet (within the grace period)". */
export function fineSoFarText(f: LibraryLoanFine): string {
  const counted = `${f.units} ${f.unit}${f.units === 1 ? '' : 's'}`;
  return Number(f.amount) > 0
    ? `${formatMoney(f.amount, f.currency)} if back now (${counted})`
    : `No fine if back now (${counted}, within the grace period or the most a loan is fined)`;
}
