import { describe, it, expect } from 'vitest';
import { eventText, nextAction, requestNumber, statusesOf, whereItIs } from '../../components/bridge/illRequestText';
import { forWhomFormOf, forWhomOf } from '../../components/bridge/illForWhom';
import type { IllEvent, IllRequest, IllStatus } from '../../lib/api/illRequests';

const library = (name: string) => ({ library_id: name, name, code: name });
const request = (extra: Partial<IllRequest>) => ({
  borrower: library('Maple'), lender: library('Oak'), respond_by: '2026-12-14', due_on: null, overdue: false, events: [], ...extra,
}) as unknown as IllRequest;
const event = (what: string, detail: Record<string, unknown> = {}, name: string | null = 'Oak'): IllEvent =>
  ({ at: '2026-12-08T09:00:00Z', what, library: name, who: null, detail });

describe('where a request is', () => {
  it.each<[IllStatus, Partial<IllRequest>, string]>([
    ['review', {}, 'A reader asked for it. No library has been asked yet.'],
    ['asking', {}, 'Maple would like it from Oak, which has until Dec 14, 2026 to answer.'],
    ['asking', { lender: null }, 'The libraries left to ask are closed. One will be asked when it opens.'],
    ['unfilled', {}, 'There’s no library left to ask.'],
    ['unfilled', { events: [event('unfilled', { why: 'too_late' })] }, 'The day it was needed by has passed.'],
    ['sending', {}, 'Oak is going to send it to Maple.'],
    ['shipped', { due_on: '2027-01-05' }, 'Oak has sent it to Maple. It is due back on Jan 5, 2027.'],
    ['received', { due_on: '2026-12-01', overdue: true }, 'Maple has it. It was due back on Dec 1, 2026.'],
    ['returned', {}, 'Maple has sent it back to Oak.'],
    ['done', {}, 'It’s back at Oak.'],
    ['cancelled', {}, 'It isn’t wanted any more.'],
    ['lost', {}, 'It was lost between Oak and Maple.'],
  ])('%s', (status, extra, said) => expect(whereItIs(request({ status, ...extra }))).toBe(said));
});

describe('what has been done', () => {
  it.each<[IllEvent, string]>([
    [event('asked', { respond_by: '2026-12-14' }), 'Oak was asked, to answer by Dec 14, 2026'],
    [event('cannot', { reason: 'in_use' }), 'Oak can’t lend it: on loan or on hold'],
    [event('cannot', { reason: 'nonsense' }), 'Oak can’t lend it: another reason'],
    [event('shipped', { due_on: '2027-01-05' }), 'Oak sent it, due back on Jan 5, 2027'],
    [event('renewed', { due_on: '2027-01-19' }), 'Oak gave until Jan 19, 2027'],
    [event('expired', {}, null), 'A library no longer listed didn’t answer in time'],
    [event('undone', { undid: 'shipped' }), 'Undone: sent'],
    [event('undone'), 'Undone: the last step'],
    [event('placed', { by: 'reader' }), 'The reader asked for it'],
    [event('renewal_asked', { by: 'reader' }), 'The reader asked for more time'],
    [event('cancelled', { by: 'reader' }), 'The reader cancelled it'],
    [event('something_new'), 'something_new'],
  ])('%#', (e, said) => expect(eventText(e)).toBe(said));

  it.each([
    'placed', 'approved', 'lenders', 'waiting', 'unfilled', 'will_send', 'received', 'collected', 'renewal_asked',
    'renewal_refused', 'returned', 'done', 'lost', 'cancelled', 'changed',
  ])('says %s in words', (what) => expect(eventText(event(what))).not.toBe(what));
});

describe('what is done next', () => {
  it('is what is expected, if one may', () => {
    expect(nextAction({ status: 'shipped', renewal: null, may: ['undo', 'receive'] })).toBe('receive');
    expect(nextAction({ status: 'shipped', renewal: null, may: ['undo'] })).toBeNull();
    expect(nextAction({ status: 'received', renewal: 'asked', may: ['return', 'renew'] })).toBe('renew');
    expect(nextAction({ status: 'done', renewal: null, may: [] })).toBeNull();
  });
  it('leaves a lender what only its borrower sees', () => {
    expect(statusesOf('borrowing')).toContain('review');
    expect(statusesOf('lending')).not.toContain('review');
  });
});

describe('a request’s number', () => {
  it.each([['12', 12], ['ILL12', 12], ['ill 12', 12], ['ILL-12 ', 12], ['#12', 12], ['Emma', null], ['1234567890123', null], ['', null]])(
    '%s', (text, number) => expect(requestNumber(text)).toBe(number));
});

it('who it’s for is trimmed, and left out when it isn’t given', () => {
  expect(forWhomOf({ ...forWhomFormOf(), patron_name: ' Ann ', note: ' ' })).toMatchObject({ patron_name: 'Ann', note: null, needed_by: null });
});
