/**
 * Helpers for a report's view: which columns, sorted how, which rows
 * (ReportViewEditor, LibraryReportsPage; services/library_report_views.py).
 */
import type { LibraryReportFilterOp, LibraryReportView } from '../../lib/api/library';

export const FILTER_OPS: { value: LibraryReportFilterOp; label: string }[] = [
  { value: 'contains', label: 'contains' },
  { value: 'is', label: 'is' },
  { value: 'at_least', label: 'is at least' },
  { value: 'at_most', label: 'is at most' },
];

export const EMPTY_VIEW: LibraryReportView = { columns: [], sort: null, descending: false, filters: [] };

/** The view as it is sent: its columns left empty when they are every
 * column in the report's order, and filters without a value dropped. */
export function tidy(view: LibraryReportView, all: { field: string }[]): LibraryReportView {
  const every = all.map((c) => c.field);
  const columns = view.columns.length === every.length && view.columns.every((c, i) => c === every[i]) ? [] : view.columns;
  return { ...view, columns, filters: view.filters.filter((f) => f.value.trim()) };
}
