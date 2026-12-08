import { describe, it, expect } from 'vitest';
import {
  actionLabel, eventText, mayDo, nextAction, outsideStatus, requestNumber, statusesOf, told, whereItIs,
} from '../../components/bridge/illRequestText';
import { forWhomFormOf, forWhomOf } from '../../components/bridge/illForWhom';
import type { IllEvent, IllOutside, IllRequest, IllStatus } from '../../lib/api/illRequests';

const library = (name: string) => ({ library_id: name, name, code: name });
const request = (extra: Partial<IllRequest>) => ({
  borrower: library('Maple'), lender: library('Oak'), attempts: [], respond_by: '2026-12-14', due_on: null, overdue: false, events: [], ...extra,
}) as unknown as IllRequest;
const event = (what: string, detail: Record<string, unknown> = {}, name: string | null = 'Oak'): IllEvent =>
  ({ at: '2026-12-08T09:00:00Z', what, library: name, who: null, detail });

const outside = (side: IllOutside['side'], extra: Partial<IllOutside> = {}): IllOutside =>
  ({ side, library: 'Far', how: null, system: null, number: null, status: null, link: null, unsent: [], ...extra });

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
    ['review', { outside: outside('borrower') }, 'Maple, which is outside the group, would like it. No library has been asked yet.'],
    ['cancelled', { outside: outside('borrower') }, 'It isn’t wanted any more.'],
    ['cancelled', { outside: outside('borrower'), events: [event('unfilled')] }, 'No library in the group could lend it.'],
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
    [event('passed_on'), 'Oak asked for it elsewhere'],
    [event('passed_on', { number: 'W-7' }), 'Oak asked for it elsewhere, where it’s W-7'],
    [event('not_told', { told: 'returned', why: 'It couldn\'t be reached' }), 'Oak couldn’t be told that it has been sent back: it couldn\'t be reached'],
    [event('not_told'), 'Oak couldn’t be told what happened'],
    [event('late', { status: 'WillSupply' }), 'Oak answered after it had stopped being asked: Going to be sent'],
    [event('cancel_refused'), 'Oak couldn’t cancel it'],
    [event('noted'), 'A note from Oak'],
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

describe('a library outside the group', () => {
  it('is spoken of, not for', () => {
    expect(actionLabel('ship', null)).toBe('We’ve sent it');
    expect(actionLabel('ship', outside('lender'))).toBe('They’ve sent it');
    expect(actionLabel('return', outside('lender'))).toBe('We’ve sent it back');
    expect(actionLabel('return', outside('borrower'))).toBe('They’ve sent it back');
    expect(actionLabel('undo', outside('borrower'))).toBe('Undo the last step');
    expect(actionLabel('pass_on', outside('lender'))).toBe('We’ve asked them');
    expect(actionLabel('pass_on', outside('lender', { status: 'passed_on' }))).toBe('Give its number there');
  });

  it('is asked by hand, unless its system is told', () => {
    const asking = (o: IllOutside, may: IllRequest['may'] = ['pass_on', 'will_send']) => request({ status: 'asking', renewal: null, may, outside: o });
    expect(nextAction(asking(outside('lender')))).toBe('pass_on');
    expect(nextAction(asking(outside('lender', { status: 'passed_on' })))).toBe('will_send');
    expect(nextAction(asking(outside('lender', { how: 'openurl' })))).toBe('pass_on');
    expect(nextAction(asking(outside('lender', { how: 'iso18626' })))).toBe('will_send');
    expect(mayDo(asking(outside('lender', { how: 'illiad' })), 'pass_on')).toBe(false);
    expect(mayDo(asking(outside('lender', { how: 'illiad', unsent: [{ message_id: 'm', what: 'asked', failed: true, why: null }] })), 'pass_on')).toBe(true);
    expect(mayDo(asking(outside('lender'), []), 'pass_on')).toBe(false);
  });

  it('has libraries chosen for it before any are asked', () => {
    const review = (attempts: unknown[]) => request({
      status: 'review', renewal: null, may: ['approve', 'lenders'], outside: outside('borrower'), attempts: attempts as IllRequest['attempts'],
    });
    expect(nextAction(review([]))).toBe('lenders');
    expect(mayDo(review([]), 'approve')).toBe(false);
    expect(nextAction(review([{ status: 'queued' }]))).toBe('approve');
  });

  it('has its system’s word for how it is', () => {
    expect(outsideStatus('Loaned')).toBe('Sent');
    expect(outsideStatus('Awaiting Copyright Clearance')).toBe('Awaiting Copyright Clearance');
    expect(told('shipped')).toBe('that it has been sent');
    expect(told('nonsense')).toBe('what happened');
  });
});
