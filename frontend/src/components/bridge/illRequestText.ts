/** What interlibrary loan calls things. */
import type {
  IllActionName, IllAttempt, IllEvent, IllListSide, IllOutside, IllRefusal, IllRequest, IllRouteLender, IllStatus,
} from '../../lib/api/illRequests';
import { formatDayShort } from '@/lib/formatters';

export const ILL_STATUSES: IllStatus[] = [
  'review', 'asking', 'unfilled', 'sending', 'shipped', 'received', 'returned', 'done', 'cancelled', 'lost',
];

/** A request's status, to the library that wants it and the one lending it. */
export const STATUS_LABELS: Record<IllListSide, Record<IllStatus, string>> = {
  borrowing: {
    review: 'To approve', asking: 'Asking libraries', unfilled: 'Nobody could lend it', sending: 'About to be sent',
    shipped: 'On its way here', received: 'Here', returned: 'On its way back', done: 'Finished', cancelled: 'Cancelled',
    lost: 'Lost',
  },
  lending: {
    review: 'Not asked yet', asking: 'To answer', unfilled: 'Nobody could lend it', sending: 'To send',
    shipped: 'On its way there', received: 'On loan', returned: 'On its way back', done: 'Finished', cancelled: 'Cancelled',
    lost: 'Lost',
  },
};

/** The steps a request goes through, and which one it's at: null if it stopped. */
export const ILL_STAGES = ['Requested', 'Accepted', 'Sent', 'Received', 'Returned', 'Finished'] as const;
export const illStageOf = (status: IllStatus): number | null => ({
  review: 0, asking: 0, unfilled: 0, sending: 1, shipped: 2, received: 3, returned: 4, done: 5, cancelled: null, lost: null,
})[status];

/** The statuses each side has requests of. */
export const statusesOf = (side: IllListSide) =>
  side === 'borrowing' ? ILL_STATUSES : ILL_STATUSES.filter((s) => s !== 'review' && s !== 'unfilled');

export const REFUSALS: Record<IllRefusal, string> = {
  not_on_shelf: 'It isn’t on the shelf',
  in_use: 'It’s on loan or on hold',
  not_lent: 'We don’t lend it',
  not_owned: 'We don’t have it',
  poor_condition: 'It’s in poor condition',
  on_order: 'It hasn’t come yet',
  closed: 'We’re closed',
  other: 'Another reason',
};

/** The same, of another library. */
export const THEIR_REFUSALS: Record<IllRefusal, string> = {
  not_on_shelf: 'not on the shelf',
  in_use: 'on loan or on hold',
  not_lent: 'doesn’t lend it',
  not_owned: 'doesn’t have it',
  poor_condition: 'in poor condition',
  on_order: 'hasn’t come yet',
  closed: 'closed',
  other: 'another reason',
};

export const ATTEMPT_LABELS: Record<IllAttempt['status'], string> = {
  queued: 'To be asked', asked: 'Being asked', yes: 'Yes', no: 'No', expired: 'Didn’t answer', withdrawn: 'Not asked',
};

export const WHY_NOT: Record<NonNullable<IllRouteLender['why']>, string> = {
  own: 'the library it’s for',
  not_lending: 'doesn’t lend now',
  blocked: 'on the list not to ask',
  format: 'doesn’t lend this format',
  not_lent: 'doesn’t lend its copy',
  limit: 'more than are asked for one request',
};

export const ACTION_LABELS: Record<Exclude<IllActionName, 'message'>, string> = {
  approve: 'Ask other libraries',
  lenders: 'Choose libraries to ask',
  cancel: 'Cancel the request',
  receive: 'It has arrived',
  collect: 'The reader has it',
  ask_renewal: 'Ask for more time',
  return: 'We’ve sent it back',
  will_send: 'We’ll send it',
  cannot: 'We can’t',
  ship: 'We’ve sent it',
  renew: 'Give more time',
  refuse_renewal: 'Can’t give more time',
  complete: 'It’s back',
  lost: 'It’s lost',
  undo: 'Undo the last step',
  pass_on: 'We’ve asked them',
};

/** The same, of what a library outside the group has done. */
const THEIR_ACTIONS: Partial<Record<IllActionName, string>> = {
  will_send: 'They’ll send it',
  cannot: 'They can’t',
  ship: 'They’ve sent it',
  renew: 'They’ve given more time',
  refuse_renewal: 'They can’t give more time',
  complete: 'They have it back',
  receive: 'They have it',
  ask_renewal: 'They’d like more time',
  return: 'They’ve sent it back',
};

/** Whether doing something is saying what a library outside the group has done. */
export const isTheirs = (action: IllActionName, outside: IllOutside | null): boolean =>
  !!outside && action in THEIR_ACTIONS && (SIDE_ACTIONS[outside.side] as IllActionName[]).includes(action);

/** What to call doing something to a request. */
export function actionLabel(action: Exclude<IllActionName, 'message'>, outside: IllOutside | null): string {
  if (action === 'pass_on' && (outside?.number || outside?.status)) return 'Give its number there';
  return (isTheirs(action, outside) && THEIR_ACTIONS[action]) || ACTION_LABELS[action];
}

/** Whether someone here asks a library outside the group, rather than its system being told. */
const byHand = (outside: IllOutside) => outside.how === null || outside.how === 'openurl' || outside.unsent.length > 0;

/** What each side does, the likeliest first. */
export const SIDE_ACTIONS: Record<'borrower' | 'lender' | 'either', Exclude<IllActionName, 'message'>[]> = {
  borrower: ['approve', 'pass_on', 'collect', 'return', 'ask_renewal', 'lenders', 'receive', 'cancel'],
  lender: ['will_send', 'ship', 'cannot', 'renew', 'refuse_renewal', 'complete'],
  either: ['undo', 'lost'],
};

/** Those that ask for more before they are done. */
export const ASKS_MORE = new Set<IllActionName>(['pass_on', 'lenders', 'cancel', 'ask_renewal', 'cannot', 'ship', 'renew', 'refuse_renewal', 'lost']);

/** Whether something can be done to a request, and is worth offering. */
export function mayDo(r: Pick<IllRequest, 'may' | 'outside' | 'attempts'>, action: IllActionName): boolean {
  if (!r.may.includes(action)) return false;
  if (action === 'pass_on') return !!r.outside && byHand(r.outside);
  // With nobody to ask, there's only choosing whom.
  return action !== 'approve' || r.attempts.some((a) => a.status === 'queued');
}

/** The step expected next. */
export function nextAction(r: Pick<IllRequest, 'status' | 'renewal' | 'may' | 'outside' | 'attempts'>): IllActionName | null {
  if (r.status === 'asking' && r.outside?.side === 'lender' && !r.outside.status && mayDo(r, 'pass_on')) return 'pass_on';
  const likely: IllActionName[] = r.renewal === 'asked'
    ? ['renew']
    : ({
      review: ['approve', 'lenders'], asking: ['will_send'], unfilled: ['lenders'], sending: ['ship'], shipped: ['receive'],
      received: ['return'], returned: ['complete'],
    } as Partial<Record<IllStatus, IllActionName[]>>)[r.status] ?? [];
  return likely.find((a) => mayDo(r, a)) ?? null;
}

const day = (value: unknown) => (typeof value === 'string' ? formatDayShort(value) : '');

/** Where a request is now, in a sentence or two. */
export function whereItIs(r: IllRequest): string {
  const borrower = r.borrower.name;
  const lender = r.lender?.name ?? 'the lending library';
  const due = r.due_on ? ` It ${r.overdue ? 'was' : 'is'} due back on ${day(r.due_on)}.` : '';
  switch (r.status) {
    case 'review':
      return r.outside?.side === 'borrower'
        ? `${borrower}, which is outside the group, would like it. No library has been asked yet.`
        : 'A reader asked for it. No library has been asked yet.';
    case 'asking':
      return r.lender
        ? `${borrower} would like it from ${lender}, which has until ${day(r.respond_by)} to answer.`
        : 'The libraries left to ask are closed. One will be asked when it opens.';
    case 'unfilled': {
      const last = [...r.events].reverse().find((e) => e.what === 'unfilled');
      return last?.detail.why === 'too_late' ? 'The day it was needed by has passed.' : 'There’s no library left to ask.';
    }
    case 'sending': return `${lender} is going to send it to ${borrower}.`;
    case 'shipped': return `${lender} has sent it to ${borrower}.${due}`;
    case 'received': return `${borrower} has it.${due}`;
    case 'returned': return `${borrower} has sent it back to ${lender}.`;
    case 'done': return `It’s back at ${lender}.`;
    case 'cancelled':
      return r.outside?.side === 'borrower' && r.events.some((e) => e.what === 'unfilled')
        ? 'No library in the group could lend it.' : 'It isn’t wanted any more.';
    case 'lost': return `It was lost between ${lender} and ${borrower}.`;
  }
}

/** Something that was done to a request. */
export function eventText(e: IllEvent): string {
  const library = e.library ?? 'A library no longer listed';
  const d = e.detail;
  // Readers can do some of it themselves.
  const reader = d.by === 'reader';
  switch (e.what) {
    case 'placed': return reader ? 'The reader asked for it' : 'Requested';
    case 'approved': return 'Approved';
    case 'asked': return `${library} was asked, to answer by ${day(d.respond_by)}`;
    case 'lenders': return 'Libraries to ask changed';
    case 'waiting': return 'Waiting for a library to open';
    case 'unfilled': return d.why === 'too_late' ? 'Too late to ask another library' : 'No library left to ask';
    case 'will_send': return `${library} will send it`;
    case 'cannot': return `${library} can’t lend it: ${THEIR_REFUSALS[d.reason as IllRefusal] ?? 'another reason'}`;
    case 'expired': return `${library} didn’t answer in time`;
    case 'shipped': return `${library} sent it, due back on ${day(d.due_on)}`;
    case 'received': return `It arrived at ${library}`;
    case 'collected': return 'The reader collected it';
    case 'renewal_asked': return reader ? 'The reader asked for more time' : `${library} asked for more time`;
    case 'renewed': return `${library} gave until ${day(d.due_on)}`;
    case 'renewal_refused': return `${library} couldn’t give more time`;
    case 'returned': return `${library} sent it back`;
    case 'done': return `It’s back at ${library}`;
    case 'lost': return 'Marked as lost';
    case 'cancelled': return reader ? 'The reader cancelled it' : 'Cancelled';
    case 'undone': return `Undone: ${UNDONE[d.undid as string] ?? 'the last step'}`;
    case 'changed': return 'Details changed';
    case 'passed_on': return d.number ? `${library} asked for it elsewhere, where it’s ${String(d.number)}` : `${library} asked for it elsewhere`;
    case 'not_told': return `${library} couldn’t be told ${told(d.told)}${d.why ? `: ${inSentence(String(d.why))}` : ''}`;
    case 'late': return `${library} answered after it had stopped being asked: ${outsideStatus(String(d.status ?? ''))}`;
    case 'cancel_refused': return `${library} couldn’t cancel it`;
    case 'noted': return `A note from ${library}`;
    default: return e.what;
  }
}

const UNDONE: Record<string, string> = {
  shipped: 'sent', received: 'arrived', returned: 'sent back', done: 'back', lost: 'lost',
};

/** The number on a request's strap, as typed or scanned: "ILL 12" is 12. */
export function requestNumber(text: string): number | null {
  const found = /^\s*(?:ill)?[\s#-]*(\d{1,9})\s*$/i.exec(text);
  return found ? Number(found[1]) : null;
}

/** How a request is getting on in a system outside the group: as it says, in
 *  ISO 18626's words for it or its own. */
export function outsideStatus(status: string): string {
  return OUTSIDE_STATUSES[status] ?? status;
}

const OUTSIDE_STATUSES: Record<string, string> = {
  passed_on: 'Asked',
  RequestReceived: 'Received',
  ExpectToSupply: 'Expected to be sent',
  WillSupply: 'Going to be sent',
  Loaned: 'Sent',
  Overdue: 'Overdue',
  Recalled: 'Wanted back',
  RetryPossible: 'Not now, though it could be later',
  Unfilled: 'They can’t lend it',
  HoldReturn: 'To be kept until they ask for it back',
  LoanCompleted: 'Back with them',
  CompletedWithoutReturn: 'Finished, without being sent back',
  Cancelled: 'Cancelled',
};

/** What a system wasn't told, to follow "told". */
export function told(what: unknown): string {
  return TOLD[String(what)] ?? 'what happened';
}

const TOLD: Record<string, string> = {
  asked: 'that you’d like it',
  cancelled: 'that it isn’t wanted any more',
  received: 'that it has arrived',
  returned: 'that it has been sent back',
  renewal_asked: 'that you’d like more time',
  message: 'what you wrote',
  lost: 'that it’s lost',
  will_send: 'that it will be sent',
  shipped: 'that it has been sent',
  unfilled: 'that it can’t be lent',
  done: 'that it’s back',
  renewed: 'that they have more time',
  renewal_refused: 'that they can’t have more time',
  cancel_refused: 'that it’s too late to cancel',
  status: 'how it’s getting on',
};

/** "It couldn't be reached", to follow a colon. */
export function inSentence(why: string): string {
  return why.charAt(0).toLowerCase() + why.slice(1);
}
