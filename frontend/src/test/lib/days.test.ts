/** Dates read in a time zone west of Greenwich, where a plain day goes wrong. */
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { daysUntil, fromLocalInput, isPastDay, localDay, toLocalDate, toLocalInput, today } from '../../lib/days';
import { formatDateLong, formatDateMonth, formatDateShort, formatDayShort, formatRelativeTime } from '../../lib/formatters';
import { formatDateShort as formatInZone } from '../../lib/timezone';

describe.each(['America/Los_Angeles', 'UTC', 'Pacific/Auckland'])('days in %s', (zone) => {
  beforeAll(() => {
    vi.stubEnv('TZ', zone);
    expect(new Intl.DateTimeFormat().resolvedOptions().timeZone).toBe(zone);
  });
  afterEach(() => vi.useRealTimers());
  afterAll(() => vi.unstubAllEnvs());

  it('shows a plain day as that day', () => {
    expect(formatDateShort('2027-03-01', 'en-US')).toBe('Mar 1, 2027');
    expect(formatDayShort('2027-03-01', 'en-US')).toBe('Mar 1, 2027');
    expect(formatDateLong('2027-03-01', 'en-US')).toBe('March 1, 2027');
    expect(formatDateMonth('2027-03-01', 'en-US')).toBe('Mar 2027');
    expect(formatInZone('2027-03-01', 'America/New_York', 'en-US')).toBe('Mar 1, 2027');
    expect(formatRelativeTime('2020-03-01', 'en-US')).toBe('Mar 1, 2020');
    expect(toLocalDate('2027-01-01').getFullYear()).toBe(2027);
    expect(localDay('2027-03-01')).toBe('2027-03-01');
  });

  it('counts in whole days, whatever the hour', () => {
    vi.useFakeTimers();
    for (const hour of [0, 9, 23]) {
      vi.setSystemTime(new Date(2027, 2, 10, hour, 30));
      expect(today()).toBe('2027-03-10');
      expect(daysUntil('2027-03-10')).toBe(0);
      expect(daysUntil('2027-03-11')).toBe(1);
      expect(daysUntil('2027-04-09')).toBe(30);
      expect(isPastDay('2027-03-10')).toBe(false);
      expect(isPastDay('2027-03-09')).toBe(true);
    }
    expect(isPastDay(null)).toBe(false);
  });

  it('keeps a time typed in a form through a save and a reload', () => {
    const sent = fromLocalInput('2027-06-01T18:00');
    expect(sent).toBe(new Date(2027, 5, 1, 18, 0).toISOString());
    expect(toLocalInput(sent)).toBe('2027-06-01T18:00');
    expect(fromLocalInput('')).toBeNull();
    expect(toLocalInput(null)).toBe('');
  });
});
