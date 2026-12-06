/**
 * Words for the log of staff shown patrons' details (LibraryPatronReadsPage,
 * PatronReads). The server labels each row too (services/library_reads.py
 * LABELS); these are for choosing one in a filter.
 */
import type { PatronReadWhat } from '../../lib/api/library';

export const READ_WHAT_LABELS: Record<PatronReadWhat, string> = {
  record: 'Their record',
  list: 'The list of patrons',
  loans: 'Their loans',
  holds: 'Their holds',
  requests: 'Their reading-room requests',
  charges: 'What they owe',
  notices: 'Notices to them',
  visits: 'The sign-in register',
  blocks: 'Their blocks',
  sharing: 'Their consents and data shared',
  history: 'Changes to their record',
  reports: 'A report',
  reads: 'This log',
};

export const READ_WHATS = Object.keys(READ_WHAT_LABELS) as PatronReadWhat[];

export function timesText(times: number): string {
  return times === 1 ? 'Once' : `${times.toLocaleString()} times`;
}

/** How long the library keeps a day of the log, for saying so. */
export function keptText(days: number | null | undefined): string {
  if (days === null) return 'Each day is kept for good.';
  if (days === undefined) return '';
  if (days % 365 === 0) {
    const years = days / 365;
    return `Each day is kept for ${years === 1 ? 'a year' : `${years} years`}.`;
  }
  return `Each day is kept for ${days === 1 ? 'a day' : `${days.toLocaleString()} days`}.`;
}
