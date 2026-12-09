/** What interlibrary loan tells readers. */
import type { ReaderRequest } from '../../lib/api/illReaders';
import { formatDayShort } from '@/lib/formatters';

/** Where a reader's request is, in a few words. */
export function readerStatus(r: ReaderRequest): string {
  switch (r.status) {
    case 'review': return 'Requested';
    case 'asking': return 'Asking other libraries';
    case 'unfilled': return 'Not found yet';
    case 'sending': return 'About to be sent';
    case 'shipped': return 'On its way';
    case 'received': return r.overdue ? 'Overdue' : r.collected ? 'You have it' : 'Here for you';
    case 'returned':
    case 'done': return 'Returned';
    case 'cancelled': return 'Cancelled';
    case 'lost': return 'Lost';
  }
}

/** The same, in a sentence or two. */
export function readerSentence(r: ReaderRequest): string {
  const mine = r.library.name;
  const lender = r.lender ?? 'the library lending it';
  const due = r.due_on && formatDayShort(r.due_on);
  switch (r.status) {
    case 'review': return `${mine} will look at your request, then ask other libraries for it.`;
    case 'asking': return 'No library has said yes yet.';
    case 'unfilled': return `No library has been able to lend it so far. ${mine} is seeing what else can be done.`;
    case 'sending': return `${capital(lender)} is going to send it to ${mine}.`;
    case 'shipped': return `${capital(lender)} has sent it to ${mine}. You’ll be told when it comes.`;
    case 'received':
      if (r.overdue && due) return `It was due back at ${mine} on ${due}.`;
      if (r.collected) return `Bring it back to ${mine}${due ? ` by ${due}` : ' when you’ve finished with it'}.`;
      return `It’s at ${mine}, ready for you.${due ? ` It’s due back there on ${due}.` : ''}`;
    case 'returned':
    case 'done': return 'It’s on its way back to the library that lent it. There’s nothing more to do.';
    case 'cancelled': return 'There’s nothing more to do.';
    case 'lost': return `${mine} can tell you more.`;
  }
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export const STAGES = ['Requested', 'A library will lend it', 'On its way', 'At your library', 'Returned'];

/** How far it has got; null if it stopped. */
export function stageOf(r: ReaderRequest): number | null {
  switch (r.status) {
    case 'review': case 'asking': case 'unfilled': return 0;
    case 'sending': return 1;
    case 'shipped': return 2;
    case 'received': return 3;
    case 'returned': case 'done': return 4;
    default: return null;
  }
}

export const isOver = (r: ReaderRequest) => ['returned', 'done', 'cancelled', 'lost'].includes(r.status);
