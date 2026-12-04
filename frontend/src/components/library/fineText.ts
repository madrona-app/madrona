/**
 * How fines and charges are said on the staff pages and in the public
 * catalog: money in the library's currency, overdue time, what a fine policy
 * charges. Kept out of the .tsx files so those export components only.
 */
import type {
  FineUnit, LibraryCharge, LibraryFinePolicy, LibraryLoanFine, LibraryLoanFound, LibraryLostCharge, LibraryLostFees,
} from '../../lib/api/library';
import { formatDayShort } from '../../lib/formatters';
import { today } from '../../lib/libraryDates';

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

/** "£0.25 a day; none if back within 2 days; at most £5.00 a loan; closed days not counted". */
export function finePolicySummary(p: LibraryFinePolicy, currency: string): string {
  if (!p.overdue_fine) return 'No fine for being late';
  const per = p.overdue_fine_unit === 'hour' ? 'an hour' : 'a day';
  const parts = [`${formatMoney(p.overdue_fine, currency)} ${per}`];
  if (p.grace_period > 0) parts.push(`none if back within ${plural(p.grace_period, p.overdue_fine_unit)}`);
  if (p.max_overdue_fine) parts.push(`at most ${formatMoney(p.max_overdue_fine, currency)} a loan`);
  parts.push(p.count_closed_days ? 'closed days counted' : 'closed days not counted');
  return parts.join('; ');
}

/** "Lost: the replacement cost, else £20.00, and £5.00 processing; the charge
 * for the copy refunded if it comes back within 30 days". */
export function lostPolicySummary(p: LibraryFinePolicy, currency: string): string {
  const copy = p.charge_replacement_cost
    ? (p.lost_item_fee ? `the replacement cost, else ${formatMoney(p.lost_item_fee, currency)}` : 'the replacement cost')
    : (p.lost_item_fee ? formatMoney(p.lost_item_fee, currency) : '');
  const charged = [copy, p.lost_processing_fee ? `${formatMoney(p.lost_processing_fee, currency)} processing` : '']
    .filter(Boolean).join(' and ');
  const after = p.lost_after_days ? `; counted as lost ${plural(p.lost_after_days, 'day')} after the due day` : '';
  if (!charged) return `Lost: nothing charged${after}`;
  const refunded = [
    p.refund_lost_fee && copy ? 'the charge for the copy' : '',
    p.refund_processing_fee && p.lost_processing_fee ? 'the processing fee' : '',
  ].filter(Boolean).join(' and ');
  if (!refunded) return `Lost: ${charged}; nothing refunded if it comes back${after}`;
  const when = p.lost_refund_days ? `if it comes back within ${plural(p.lost_refund_days, 'day')}` : 'whenever it comes back';
  return `Lost: ${charged}; ${refunded} refunded ${when}${after}`;
}

/** "Counted as lost on Jan 9, 2027 if it isn't back." Once the day has
 * come, the hourly check counts it. */
export function lostOnText(day: string, now: string = today()): string {
  return day > now
    ? `Counted as lost on ${formatDayShort(day)} if it isn't back.`
    : "Counted as lost within the hour if it isn't back.";
}

/** The same, said to the patron in the catalog. */
export function lostOnForPatron(day: string, now: string = today()): string {
  return day > now
    ? `If it isn't back before ${formatDayShort(day)}, it will be counted as lost.`
    : 'It is about to be counted as lost.';
}

/** What declaring a loan lost would charge: ["£35.00 for the copy (its
 * replacement cost)", "£5.00 processing"]. */
export function lostFeesLines(f: LibraryLostFees): string[] {
  return [
    f.for_copy ? `${formatMoney(f.for_copy, f.currency)} for the copy${f.from_copy ? ' (its replacement cost)' : ''}` : '',
    f.processing ? `${formatMoney(f.processing, f.currency)} for processing` : '',
  ].filter(Boolean);
}

/** "Refunded if it comes back within 30 days: the charge for the copy." */
export function lostRefundText(f: LibraryLostFees): string {
  const refunded = [
    f.refunds_copy ? 'the charge for the copy' : '', f.refunds_processing ? 'the processing fee' : '',
  ].filter(Boolean);
  if (refunded.length === 0) return 'Nothing is refunded if it comes back.';
  const when = f.refund_days ? `within ${plural(f.refund_days, 'day')}` : '';
  return `If it comes back${when ? ` ${when}` : ''}, ${refunded.join(' and ')} ${refunded.length > 1 ? 'are' : 'is'} refunded.`;
}

/** "Charged £35.00 for the lost copy and £5.00 processing." */
export function lostChargedText(charges: LibraryLostCharge[]): string {
  if (charges.length === 0) return 'Nothing was charged for it.';
  const parts = charges.map((c) => (c.kind === 'lost'
    ? `${formatMoney(c.amount, c.currency)} for the lost copy`
    : `${formatMoney(c.amount, c.currency)} processing`));
  return `Charged ${parts.join(' and ')}.`;
}

/** What finding a copy declared lost did: "Atlas had been declared lost.
 * £20.00 is no longer owed. £8.00 they paid is owed back to them: give it
 * back from their charges. The processing fee stands." */
export function foundText(f: LibraryLoanFound, copy: string): string {
  if (!f.in_time && f.kept.length > 0) {
    return `${copy} had been declared lost, too long ago for a refund: the charges for it stand.`;
  }
  const parts = [`${copy} had been declared lost.`];
  if (Number(f.no_longer_owed) > 0) parts.push(`${formatMoney(f.no_longer_owed, f.currency)} is no longer owed.`);
  if (Number(f.refund_due) > 0) parts.push(`${formatMoney(f.refund_due, f.currency)} they paid is owed back to them: give it back from their charges.`);
  if (f.kept.length > 0) {
    const kept = f.kept.map((c) => (c.kind === 'lost' ? 'the charge for the copy' : 'the processing fee')).join(' and ');
    parts.push(`${kept.charAt(0).toUpperCase()}${kept.slice(1)} ${f.kept.length > 1 ? 'stand' : 'stands'}.`);
  }
  return parts.join(' ');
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

/** What giving money back did: "Gave back £3.00. The library owes them £5.00 more." */
export function refundSummary(amount: string, refundDue: string, currency: string): string {
  const left = Number(refundDue) > 0 ? `The library owes them ${formatMoney(refundDue, currency)} more.` : 'Nothing more is owed back.';
  return `Gave back ${formatMoney(amount, currency)}. ${left}`;
}

/** What a set-off did: "Put £8.00 owed back towards what they owe. They owe nothing now. The library owes them £12.00 more." */
export function setOffSummary(amount: string, balance: string, refundDue: string, currency: string): string {
  const owed = Number(balance) > 0 ? `They owe ${formatMoney(balance, currency)}.` : 'They owe nothing now.';
  const back = Number(refundDue) > 0 ? `The library owes them ${formatMoney(refundDue, currency)} more.` : 'Nothing more is owed back.';
  return `Put ${formatMoney(amount, currency)} owed back towards what they owe. ${owed} ${back}`;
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
