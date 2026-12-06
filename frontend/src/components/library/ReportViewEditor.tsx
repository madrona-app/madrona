/**
 * ReportViewEditor — on the Reports page: which of a report's columns to
 * show and in what order, how to sort it, and which rows to keep. The
 * server applies it to every row, so files hold what the screen shows
 * (services/library_report_views.py).
 */
import { useId } from 'react';
import { ArrowDown, ArrowUp, X } from 'lucide-react';
import type { LibraryReportFilterOp, LibraryReportView } from '../../lib/api/library';
import { FILTER_OPS } from './reportViews';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const MAX_FILTERS = 10;

type Column = { field: string; label: string };

export default function ReportViewEditor({ all, view, onChange }: {
  all: Column[];
  view: LibraryReportView;
  onChange: (view: LibraryReportView) => void;
}) {
  const id = useId();
  const labels = Object.fromEntries(all.map((c) => [c.field, c.label]));
  const chosen = view.columns.length ? view.columns.filter((c) => c in labels) : all.map((c) => c.field);
  const order = [...chosen, ...all.map((c) => c.field).filter((f) => !chosen.includes(f))];

  const setColumns = (columns: string[]) => onChange({ ...view, columns });
  const toggle = (field: string, on: boolean) => {
    if (on) setColumns(order.filter((f) => f === field || chosen.includes(f)));
    else if (chosen.length > 1) setColumns(chosen.filter((f) => f !== field));
  };
  const move = (field: string, by: -1 | 1) => {
    const next = [...chosen];
    const i = next.indexOf(field);
    const j = i + by;
    if (i < 0 || j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]];
    setColumns(next);
  };
  const setFilter = (i: number, changes: Partial<LibraryReportView['filters'][number]>) =>
    onChange({ ...view, filters: view.filters.map((f, k) => (k === i ? { ...f, ...changes } : f)) });

  return (
    <div className="space-y-5">
      <fieldset>
        <legend className="text-sm font-medium text-ink mb-2">Columns, first to last</legend>
        <ul className="space-y-1">
          {order.map((field) => {
            const on = chosen.includes(field);
            const at = chosen.indexOf(field);
            return (
              <li key={field} className="flex items-center gap-2">
                <input type="checkbox" id={`${id}-col-${field}`} checked={on} className="h-4 w-4"
                  disabled={on && chosen.length === 1}
                  onChange={(e) => toggle(field, e.target.checked)} />
                <label htmlFor={`${id}-col-${field}`} className="text-sm text-ink flex-1">{labels[field]}</label>
                {on && (
                  <>
                    <button type="button" onClick={() => move(field, -1)} disabled={at === 0}
                      aria-label={`Move ${labels[field]} up`} className={`p-2 rounded text-copper-dark disabled:text-archive/50 ${focusRing}`}>
                      <ArrowUp size={16} aria-hidden="true" />
                    </button>
                    <button type="button" onClick={() => move(field, 1)} disabled={at === chosen.length - 1}
                      aria-label={`Move ${labels[field]} down`} className={`p-2 rounded text-copper-dark disabled:text-archive/50 ${focusRing}`}>
                      <ArrowDown size={16} aria-hidden="true" />
                    </button>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-sort`} className="block text-sm font-medium text-ink mb-1">Sort by</label>
          <select id={`${id}-sort`} value={view.sort ?? ''} className={fieldClass}
            onChange={(e) => onChange({ ...view, sort: e.target.value || null })}>
            <option value="">The report&apos;s own order</option>
            {all.map((c) => <option key={c.field} value={c.field}>{c.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-direction`} className="block text-sm font-medium text-ink mb-1">Direction</label>
          <select id={`${id}-direction`} value={view.descending ? 'down' : 'up'} disabled={!view.sort} className={fieldClass}
            onChange={(e) => onChange({ ...view, descending: e.target.value === 'down' })}>
            <option value="up">Smallest, earliest or A first</option>
            <option value="down">Largest, latest or Z first</option>
          </select>
        </div>
      </div>

      <fieldset>
        <legend className="text-sm font-medium text-ink mb-2">Only rows where</legend>
        {view.filters.length === 0 && <p className="text-sm text-archive mb-2">Every row, for now.</p>}
        <ul className="space-y-2">
          {view.filters.map((f, i) => (
            // Filters have no ids of their own; their place is who they are.
            <li key={i} className="grid gap-2 sm:grid-cols-[1fr_10rem_1fr_auto] items-end">
              <div>
                <label htmlFor={`${id}-f${i}-field`} className="block text-xs text-archive mb-1">Column</label>
                <select id={`${id}-f${i}-field`} value={f.field} className={fieldClass} onChange={(e) => setFilter(i, { field: e.target.value })}>
                  {all.map((c) => <option key={c.field} value={c.field}>{c.label}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor={`${id}-f${i}-op`} className="block text-xs text-archive mb-1">Test</label>
                <select id={`${id}-f${i}-op`} value={f.op} className={fieldClass}
                  onChange={(e) => setFilter(i, { op: e.target.value as LibraryReportFilterOp })}>
                  {FILTER_OPS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor={`${id}-f${i}-value`} className="block text-xs text-archive mb-1">Value</label>
                <input id={`${id}-f${i}-value`} value={f.value} maxLength={200} className={fieldClass}
                  onChange={(e) => setFilter(i, { value: e.target.value })} />
              </div>
              <button type="button" onClick={() => onChange({ ...view, filters: view.filters.filter((_, k) => k !== i) })}
                aria-label={`Remove the filter on ${labels[f.field] ?? f.field}`}
                className={`btn btn-tertiary min-h-[44px] flex items-center gap-1 ${focusRing}`}>
                <X size={16} aria-hidden="true" /> Remove
              </button>
            </li>
          ))}
        </ul>
        {view.filters.length < MAX_FILTERS && (
          <button type="button" className={`btn btn-secondary text-sm min-h-[44px] mt-2 ${focusRing}`}
            onClick={() => onChange({ ...view, filters: [...view.filters, { field: all[0]?.field ?? '', op: 'contains', value: '' }] })}>
            Add a filter
          </button>
        )}
      </fieldset>
    </div>
  );
}
