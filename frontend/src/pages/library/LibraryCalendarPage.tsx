/**
 * LibraryCalendarPage — the days the library is closed.
 *
 * Route: /organizations/:orgId/library/calendar
 *
 * The weekdays it always closes, and closures (a holiday, a stocktaking
 * week, a renovation), once or every year. Loans due on a closed day move
 * as their loan policy says, and patrons can't ask in the public catalog for
 * a copy on one. Saving a closure never moves a loan already out: the page
 * says how many fall due on closed days, and moves them to the next open
 * day when asked. A month view shows each day open or closed. Seeing all
 * this takes library.circulation.view; changing it library.circulation.manage.
 * Backend: routers/library_calendar.py.
 */
import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react';
import {
  createLibraryClosure,
  deleteLibraryClosure,
  getLibraryCalendar,
  getLibraryCalendarDays,
  libraryCalendarQueryKey,
  moveLoansOffClosedDays,
  setClosedWeekdays,
  updateLibraryClosure,
  type LibraryCalendarDay,
  type LibraryClosure,
} from '../../lib/api/library';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import TimeZoneNotice from '../../components/library/TimeZoneNotice';
import ConfirmDialog from '../../components/ConfirmDialog';
import { WEEKDAY_NAMES, daysBetween, formatMonth, monthOf } from '../../lib/libraryDates';
import { closedWeekdaysText, dayRange, monthWeeks } from '../../components/library/calendarText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';
const td = 'px-4 py-3 text-ink align-top';

function Section({ title, intro, action, children }: { title: string; intro?: ReactNode; action?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <h2 id={id} className="text-lg font-medium text-ink">{title}</h2>
        {action}
      </div>
      {intro && <div className="text-sm text-archive mb-4 space-y-2">{intro}</div>}
      {children}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Weekdays
// ---------------------------------------------------------------------------

function WeekdaysForm({ closed, onSave }: { closed: number[]; onSave: (days: number[]) => Promise<void> }) {
  const id = useId();
  const [days, setDays] = useState(() => new Set(closed));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const toggle = (n: number) => setDays((d) => {
    const next = new Set(d);
    if (next.has(n)) next.delete(n); else next.add(n);
    return next;
  });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (days.size === 7) return setError('The library must be open on at least one day of the week.');
    setSaving(true);
    try {
      await onSave([...days].sort((a, b) => a - b));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label="Weekdays the library is closed" className="space-y-4">
      {error && <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <fieldset>
        <legend className="text-sm font-medium text-ink mb-2">Closed every</legend>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {WEEKDAY_NAMES.map((name, i) => (
            <div key={name} className="flex items-center gap-2 min-h-[44px]">
              <input id={`${id}-${i + 1}`} type="checkbox" checked={days.has(i + 1)} onChange={() => toggle(i + 1)} />
              <label htmlFor={`${id}-${i + 1}`} className="text-sm text-ink">{name}</label>
            </div>
          ))}
        </div>
      </fieldset>
      <button type="submit" disabled={saving} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>{saving ? 'Saving…' : 'Save weekdays'}</button>
    </form>
  );
}

// ---------------------------------------------------------------------------
// Closures
// ---------------------------------------------------------------------------

interface ClosureDraft {
  name: string;
  starts_on: string;
  ends_on: string;
  every_year: boolean;
}

const toDraft = (c: LibraryClosure | null): ClosureDraft => ({
  name: c?.name ?? '',
  starts_on: c?.starts_on ?? '',
  ends_on: c && c.ends_on !== c.starts_on ? c.ends_on : '',
  every_year: c?.every_year ?? false,
});

function ClosureForm({ closure, onSave, onCancel }: {
  closure: LibraryClosure | null;
  onSave: (draft: ClosureDraft) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(() => toDraft(closure));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = <K extends keyof ClosureDraft>(key: K) => (value: ClosureDraft[K]) => setDraft((d) => ({ ...d, [key]: value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.name.trim()) return setError('Give the closure a name, such as Christmas Day.');
    if (!draft.starts_on) return setError('Choose the first day it is closed.');
    const last = draft.ends_on || draft.starts_on;
    if (last < draft.starts_on) return setError('The last day is on or after the first.');
    if (draft.every_year && daysBetween(draft.starts_on, last) >= 365) {
      return setError('A closure that comes every year must last less than a year.');
    }
    setSaving(true);
    try {
      await onSave(draft);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label={closure ? `Change ${closure.name}` : 'Add a closure'} className="border border-lichen rounded-lg p-4 mb-4 space-y-4">
      {error && <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-3">
        <div>
          <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name</label>
          <input id={`${id}-name`} value={draft.name} maxLength={200} onChange={(e) => set('name')(e.target.value)} aria-describedby={`${id}-name-hint`} className={fieldClass} />
          <p id={`${id}-name-hint`} className="text-xs text-archive mt-1">Patrons see it in the public catalog.</p>
        </div>
        <div>
          <label htmlFor={`${id}-starts`} className="block text-sm font-medium text-ink mb-1">First day</label>
          <input id={`${id}-starts`} type="date" value={draft.starts_on} onChange={(e) => set('starts_on')(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${id}-ends`} className="block text-sm font-medium text-ink mb-1">Last day (optional)</label>
          <input id={`${id}-ends`} type="date" min={draft.starts_on || undefined} value={draft.ends_on} onChange={(e) => set('ends_on')(e.target.value)} aria-describedby={`${id}-ends-hint`} className={fieldClass} />
          <p id={`${id}-ends-hint`} className="text-xs text-archive mt-1">Empty: the one day.</p>
        </div>
      </div>
      <div className="flex items-start gap-2">
        <input id={`${id}-yearly`} type="checkbox" checked={draft.every_year} onChange={(e) => set('every_year')(e.target.checked)} className="mt-1" />
        <label htmlFor={`${id}-yearly`} className="text-sm text-ink">
          Every year
          <span className="block text-xs text-archive">On the same dates each year from the first, such as Christmas Day.</span>
        </label>
      </div>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>{saving ? 'Saving…' : 'Save closure'}</button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

const closureInput = (d: ClosureDraft) => ({
  name: d.name.trim(),
  starts_on: d.starts_on,
  ends_on: d.ends_on || d.starts_on,
  every_year: d.every_year,
});

// ---------------------------------------------------------------------------
// The month
// ---------------------------------------------------------------------------

function MonthView({ month, today, days, loading, onMonth }: {
  month: string;
  today: string;
  days: Map<string, LibraryCalendarDay>;
  loading: boolean;
  onMonth: (offset: number) => void;
}) {
  const { weeks } = monthWeeks(month);
  const label = formatMonth(month.slice(0, 7));
  return (
    <div>
      <div className="flex items-center justify-between gap-3 mb-3">
        <button type="button" onClick={() => onMonth(-1)} className={`btn btn-tertiary min-h-[44px] ${focusRing}`} aria-label="The month before">
          <ChevronLeft size={18} aria-hidden="true" />
        </button>
        <p className="font-medium text-ink" aria-live="polite">{label}</p>
        <button type="button" onClick={() => onMonth(1)} className={`btn btn-tertiary min-h-[44px] ${focusRing}`} aria-label="The month after">
          <ChevronRight size={18} aria-hidden="true" />
        </button>
      </div>
      {loading ? <MadronaLoader label="Loading the month…" /> : (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed text-sm">
            <caption className="sr-only">{`${label}: days the library is open and closed`}</caption>
            <thead>
              <tr>
                {WEEKDAY_NAMES.map((name) => (
                  <th key={name} scope="col" className="px-1 py-2 text-center font-medium text-archive">
                    <abbr title={name} className="no-underline">{name.slice(0, 3)}</abbr>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {weeks.map((week) => (
                <tr key={week.find(Boolean)}>
                  {week.map((day, i) => {
                    if (!day) return <td key={`blank-${i}`} />;
                    const info = days.get(day);
                    const closed = info && !info.open;
                    return (
                      <td key={day} className="p-1 align-top">
                        <div
                          className={`rounded-md border min-h-[3.5rem] px-2 py-1 ${closed ? 'bg-stone/60 border-lichen' : 'border-transparent'} ${day === today ? 'ring-2 ring-bark/40' : ''}`}
                          title={info?.closed_because ?? undefined}
                        >
                          <span className={closed ? 'text-archive' : 'text-ink'}>{Number(day.slice(8))}</span>
                          {day === today && <span className="sr-only"> (today)</span>}
                          {closed && <span className="block text-xs text-archive truncate">{info.closed_because}</span>}
                        </div>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// The page
// ---------------------------------------------------------------------------

export default function LibraryCalendarPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const canManage = hasPermission('library.circulation.manage');
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<LibraryClosure | 'new' | null>(null);
  const [deleting, setDeleting] = useState<LibraryClosure | null>(null);
  const [confirmMove, setConfirmMove] = useState(false);
  const [month, setMonth] = useState<string | null>(null);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');

  const calendar = useQuery({ queryKey: libraryCalendarQueryKey(orgId), queryFn: () => getLibraryCalendar(orgId), enabled: !!orgId });
  const shown = month ?? (calendar.data ? monthOf(calendar.data.today).start : null);
  const range = shown ? monthOf(shown) : null;
  const days = useQuery({
    queryKey: ['library-calendar-days', orgId, range?.start],
    queryFn: () => getLibraryCalendarDays(orgId, range!.start, range!.end),
    enabled: !!orgId && !!range,
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: libraryCalendarQueryKey(orgId) });
    void queryClient.invalidateQueries({ queryKey: ['library-calendar-days', orgId] });
  };

  const saveWeekdays = async (closed: number[]) => {
    const saved = await setClosedWeekdays(orgId, closed);
    setSaid(`Saved. ${closedWeekdaysText(saved.closed_weekdays)}.`);
    refresh();
  };
  const saveClosure = async (draft: ClosureDraft) => {
    const existing = editing === 'new' || editing === null ? null : editing;
    const saved = existing
      ? await updateLibraryClosure(orgId, existing.closure_id, closureInput(draft))
      : await createLibraryClosure(orgId, closureInput(draft));
    setEditing(null);
    setSaid(`Saved the closure ${saved.name}.`);
    refresh();
  };
  const remove = async () => {
    const target = deleting;
    setDeleting(null);
    if (!target) return;
    setFailure('');
    try {
      await deleteLibraryClosure(orgId, target.closure_id);
      setSaid(`Deleted the closure ${target.name}.`);
      refresh();
    } catch (err) {
      setFailure((err as Error).message);
    }
  };
  const move = async () => {
    setConfirmMove(false);
    setFailure('');
    try {
      const { moved } = await moveLoansOffClosedDays(orgId);
      setSaid(`Moved ${formatNumber(moved)} loan${moved === 1 ? '' : 's'} to the next open day.`);
      refresh();
      void queryClient.invalidateQueries({ queryKey: ['library-loans', orgId] });
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const data = calendar.data;
  const dueOnClosed = data?.loans_due_on_closed_days ?? 0;
  const dayMap = new Map((days.data?.items ?? []).map((d) => [d.date, d]));

  return (
    <div className="max-w-5xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><CalendarDays size={28} className="text-bark" /></div>
          <h1 className="text-2xl font-semibold text-ink">Calendar</h1>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          The days the library is closed. A loan due on a closed day moves as its loan policy says, and patrons can&rsquo;t
          ask in the public catalog for a copy on one.
          {data && <> Days are the library&rsquo;s own, in {data.time_zone}.</>}
        </p>
      </div>

      <TimeZoneNotice orgId={orgId} />
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error">{failure}</p>}

      {calendar.isLoading ? <MadronaLoader label="Loading the calendar…" /> : calendar.error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load the calendar: {(calendar.error as Error).message}</p>
      ) : data && (
        <>
          {dueOnClosed > 0 && (
            <div className="bg-semantic-warning/10 border border-semantic-warning/30 rounded-lg px-6 py-4 mb-6 flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-ink">
                {formatNumber(dueOnClosed)} open loan{dueOnClosed === 1 ? ' is' : 's are'} due on a day the library is closed.
                Saving a closure doesn&rsquo;t move loans already out.
              </p>
              {canManage && (
                <button type="button" onClick={() => setConfirmMove(true)} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
                  Move to the next open day
                </button>
              )}
            </div>
          )}

          <Section title="Every week">
            {canManage
              ? <WeekdaysForm key={data.closed_weekdays.join(',')} closed={data.closed_weekdays} onSave={saveWeekdays} />
              : <p className="text-sm text-ink">{closedWeekdaysText(data.closed_weekdays)}.</p>}
          </Section>

          <Section
            title="Closures"
            intro={<p>Holidays, stocktaking, a renovation: days the library is closed besides the weekdays above, once or every year.</p>}
            action={canManage && editing === null && (
              <button type="button" onClick={() => setEditing('new')} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Add a closure</button>
            )}
          >
            {editing !== null && (
              <ClosureForm key={editing === 'new' ? 'new' : editing.closure_id} closure={editing === 'new' ? null : editing} onSave={saveClosure} onCancel={() => setEditing(null)} />
            )}
            {data.closures.length === 0 ? (
              <p className="text-sm text-archive">No closures yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full">
                  <caption className="sr-only">Closures</caption>
                  <thead className="bg-stone/50">
                    <tr>
                      <th scope="col" className={th}>Closure</th>
                      <th scope="col" className={th}>Dates</th>
                      <th scope="col" className={th}>Next</th>
                      {canManage && <th scope="col" className={th}><span className="sr-only">Actions</span></th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-lichen">
                    {data.closures.map((c) => (
                      <tr key={c.closure_id}>
                        <th scope="row" className={`${td} text-left font-medium`}>{c.name}</th>
                        <td className={td}>
                          {dayRange(c.starts_on, c.ends_on)}
                          {c.every_year && <span className="block text-sm text-archive">Every year</span>}
                        </td>
                        <td className={td}>
                          {c.next_starts_on && c.next_ends_on
                            ? (c.next_starts_on <= data.today ? `Now, to ${formatDayShort(c.next_ends_on)}` : dayRange(c.next_starts_on, c.next_ends_on))
                            : <span className="text-archive">Over</span>}
                        </td>
                        {canManage && (
                          <td className={td}>
                            <div className="flex flex-wrap gap-2">
                              <button type="button" onClick={() => setEditing(c)} aria-label={`Change ${c.name}`} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Change</button>
                              <button type="button" onClick={() => setDeleting(c)} aria-label={`Delete ${c.name}`} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>Delete</button>
                            </div>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>

          {shown && (
            <Section title="Month by month">
              <MonthView
                month={shown}
                today={data.today}
                days={dayMap}
                loading={days.isLoading}
                onMonth={(offset) => setMonth(monthOf(shown, offset).start)}
              />
              {days.error && <p role="alert" className="text-sm text-semantic-error mt-2">Could not load the month: {(days.error as Error).message}</p>}
            </Section>
          )}
        </>
      )}

      <ConfirmDialog
        isOpen={deleting !== null}
        onClose={() => setDeleting(null)}
        onConfirm={() => void remove()}
        title={deleting ? `Delete ${deleting.name}?` : 'Delete this closure?'}
        message="Loans already moved off it stay due when they are now."
        confirmText="Delete"
        confirmStyle="danger"
      />
      <ConfirmDialog
        isOpen={confirmMove}
        onClose={() => setConfirmMove(false)}
        onConfirm={() => void move()}
        title={`Move ${formatNumber(dueOnClosed)} loan${dueOnClosed === 1 ? '' : 's'}?`}
        message="Each is due at the end of the next open day, whatever its policy says: a loan already out is never made due sooner. Overdue loans stay as they are."
        confirmText="Move them"
      />
    </div>
  );
}
