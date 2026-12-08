/**
 * DeskLog — what came of each scan at the desk, newest first: done or not,
 * which copy, and what staff must do about it. Also said to screen readers.
 */
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, CircleAlert, Loader2 } from 'lucide-react';
import { cn } from '../../../lib/utils';
import { linkClass } from '../libraryStyles';
import { outcomeText } from './deskText';
import type { DeskEntry } from './useDeskLog';

export default function DeskLog({ label, entries, base, action }: {
  label: string;
  entries: DeskEntry[];
  /** The Library's pages. */
  base: string;
  /** Something to do about an entry. */
  action?: (entry: DeskEntry) => ReactNode;
}) {
  const last = entries.find((e) => e.state !== 'working');
  // A new element for each, so that the same words twice are said twice.
  const saying = last && <span key={last.id}>{outcomeText({ ...last, said: last.said ?? '' }, last.code)}</span>;
  return (
    <>
      <p role="status" className="sr-only">{last?.state === 'done' && saying}</p>
      <p role="alert" className="sr-only">{last?.state === 'refused' && saying}</p>
      {entries.length > 0 && (
        <ul aria-label={label} className="mt-4 space-y-2">
          {entries.map((e, i) => (
            <li
              key={e.id}
              className={cn(
                'flex gap-3 rounded-lg border px-3 py-2',
                e.state === 'refused' ? 'bg-semantic-error/10 border-semantic-error/40'
                  : i === 0 && e.state === 'done' ? 'bg-semantic-success/10 border-semantic-success/40' : 'border-lichen',
              )}
            >
              {e.state === 'working' ? <Loader2 size={20} className="mt-0.5 shrink-0 text-archive animate-spin" aria-hidden="true" />
                : e.state === 'done' ? <CheckCircle2 size={20} className="mt-0.5 shrink-0 text-semantic-success" aria-hidden="true" />
                  : <CircleAlert size={20} className="mt-0.5 shrink-0 text-semantic-error" aria-hidden="true" />}
              <div className="min-w-0 grow">
                <p className="font-medium text-ink break-words">
                  {e.recordId ? <Link to={`${base}/${e.recordId}`} className={linkClass}>{e.title}</Link> : e.title ?? e.code}
                </p>
                {e.state === 'working' ? <p className="text-sm text-archive">Just a moment…</p> : (
                  <p className={cn('text-sm', e.state === 'refused' ? 'text-semantic-error' : 'text-ink')}>{e.said}</p>
                )}
                {e.notes?.map((note) => (
                  <p key={note} className="mt-1 rounded border-l-4 border-copper bg-copper/10 px-2 py-1 text-sm font-medium text-ink">{note}</p>
                ))}
                {action?.(e)}
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
