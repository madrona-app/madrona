/**
 * What the loan desk is told: how a patron stands, and what came of lending
 * or taking back a copy. Kept out of the .tsx files so those export
 * components only.
 */
import type { LibraryDeskPatron, LibraryLoan } from '../../../lib/api/library';
import { formatDayShort, formatNumber } from '../../../lib/formatters';
import { dueText } from '../../../lib/libraryDates';
import { copyLabel } from '../libraryRequests';
import { holdShelfNotice, shelvingNotice } from '../holdText';
import { finedText, formatMoney, foundText } from '../fineText';

/** What came of a scan: the copy, what was done, and what staff must do now. */
export interface DeskOutcome {
  title?: string;
  recordId?: string;
  said: string;
  /** To be done now: take it to the hold shelf, tell the patron of a fine. */
  notes?: string[];
}

const about = (loan: LibraryLoan) => ({ title: copyLabel(loan.item), recordId: loan.item?.bib_record_id });
const some = (notes: (string | false | null | undefined)[]) => notes.filter((n): n is string => !!n);

/** "Checked out, due Dec 29, 2026." */
export function lentOutcome(loan: LibraryLoan): DeskOutcome {
  return {
    ...about(loan),
    said: `Checked out, due ${dueText(loan.due_on, loan.due_time)}.`,
    notes: some([loan.other_copy_now && `The copy put aside for them before: ${shelvingNotice(loan.other_copy_now)}`]),
  };
}

/** Back after it was due. (``overdue`` is for open loans only.) */
const cameBackLate = (loan: LibraryLoan) => !!loan.returned_at && new Date(loan.returned_at) > new Date(loan.due_at);

/** "Checked in." and, for the desk to act on, the hold it goes to, the fine
 * charged, the copy found. */
export function backOutcome(loan: LibraryLoan): DeskOutcome {
  return {
    ...about(loan),
    said: loan.found ? 'Found, and checked in.' : cameBackLate(loan) ? 'Checked in. It was overdue.' : 'Checked in.',
    notes: some([
      loan.put_aside_for && holdShelfNotice(loan.put_aside_for),
      loan.charged && finedText(loan.charged),
      loan.found && foundText(loan.found, copyLabel(loan.item)),
    ]),
  };
}

/** An outcome in a sentence or two: "Atlas: Checked in. Fined $1.25 for 5 days overdue." */
export const outcomeText = (o: DeskOutcome, scanned = '') =>
  [`${o.title ?? scanned}: ${o.said}`, ...(o.notes ?? [])].join(' ');

export interface Fact {
  key: 'loans' | 'overdue' | 'owed' | 'ready' | 'waiting';
  text: string;
  /** Bad news, or something to hand over. */
  tone?: 'bad' | 'good';
}

/** How a patron stands, in a few words each: "3 on loan", "1 overdue", "$4.50 owed". */
export function patronFacts(p: LibraryDeskPatron): Fact[] {
  const facts: (Fact | false)[] = [
    { key: 'loans', text: p.on_loan ? `${formatNumber(p.on_loan)} on loan` : 'Nothing on loan' },
    p.overdue > 0 && { key: 'overdue', text: `${formatNumber(p.overdue)} overdue`, tone: 'bad' },
    Number(p.owed) > 0 && { key: 'owed', text: `${formatMoney(p.owed, p.currency)} owed`, tone: 'bad' },
    p.holds_ready.length > 0 && { key: 'ready', text: `${formatNumber(p.holds_ready.length)} to collect`, tone: 'good' },
    p.holds_waiting > 0 && { key: 'waiting', text: `${formatNumber(p.holds_waiting)} on hold` },
  ];
  return facts.filter((f): f is Fact => !!f);
}

/** "Card P-1 · Adult · Registered until Jan 5, 2027". */
export function patronLine(p: LibraryDeskPatron): string {
  return [
    p.card_number && `Card ${p.card_number}`,
    p.category_name,
    p.expires_on && `${p.status === 'expired' ? 'Registration ended' : 'Registered until'} ${formatDayShort(p.expires_on)}`,
  ].filter(Boolean).join(' · ');
}
