import { useEffect, type ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import type { UseQueryResult } from '@tanstack/react-query';
import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ErrorState } from '../ui/ErrorState';
import { MadronaLoader } from '../ui/MadronaLoader';
import { PageHeader } from '../ui/PageHeader';

export interface Tab {
  to: string;
  label: string;
  end?: boolean;
}

const focusRing =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

/** One page of the installation area: what it is, its tabs, and what's in it. */
export function Page({ icon, title, count, intro, back, action, tabs, children }: {
  icon: LucideIcon;
  title: string;
  count?: ReactNode;
  intro?: ReactNode;
  back?: { to: string; label: string };
  action?: ReactNode;
  tabs?: Tab[];
  children: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} · Installation · Madrona`;
  }, [title]);

  return (
    <div className="mx-auto max-w-7xl p-4 sm:p-6">
      <PageHeader icon={icon} title={title} count={count} intro={intro} back={back} action={action} />
      {tabs && (
        <nav aria-label={title} className="mb-4 flex gap-6 overflow-x-auto border-b border-lichen">
          {tabs.map((tab) => (
            <NavLink
              key={tab.to}
              to={tab.to}
              end={tab.end}
              className={({ isActive }) =>
                cn(
                  'whitespace-nowrap border-b-2 px-1 py-2 text-sm font-medium no-underline',
                  focusRing,
                  isActive ? 'border-bark text-ink' : 'border-transparent text-archive hover:text-ink',
                )
              }
            >
              {tab.label}
            </NavLink>
          ))}
        </nav>
      )}
      {children}
    </div>
  );
}

export function Panel({ title, intro, action, children, className }: {
  title: string;
  intro?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn('card p-4 sm:p-5', className)}>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl">
          <h2 className="text-base font-semibold text-ink">{title}</h2>
          {intro && <p className="mt-0.5 text-sm text-archive">{intro}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

/** What a query found, or that it's still looking, or that it failed. */
export function Loaded<T>({ query, failed, children }: {
  query: UseQueryResult<T, Error>;
  failed: string;
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.isError) {
    return (
      <ErrorState variant="compact" title={failed} description={query.error.message} onRetry={() => query.refetch()} />
    );
  }
  return (
    <div className="flex justify-center py-12">
      <MadronaLoader />
    </div>
  );
}

export interface Column {
  label: string;
  /** Numbers line up on the right. */
  right?: boolean;
  /** For a column of buttons, which needs a name but not one on the page. */
  hidden?: boolean;
}

export function Table({ caption, columns, children }: { caption: string; columns: Column[]; children: ReactNode }) {
  return (
    <div className="card overflow-x-auto">
      {/* On a phone it scrolls sideways, rather than squeezing each column to a few letters. */}
      <table className={cn('w-full text-sm', columns.length > 3 && 'min-w-[44rem]')}>
        <caption className="sr-only">{caption}</caption>
        <thead className="border-b border-lichen text-archive">
          <tr>
            {columns.map((c) => (
              <th
                key={c.label}
                scope="col"
                className={cn('whitespace-nowrap px-4 py-2 font-medium', c.right ? 'text-right' : 'text-left')}
              >
                {c.hidden ? <span className="sr-only">{c.label}</span> : c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="[&>tr]:border-b [&>tr]:border-lichen [&>tr:last-child]:border-b-0 [&_td]:px-4 [&_td]:py-3 [&_td]:align-top">
          {children}
        </tbody>
      </table>
    </div>
  );
}

export function Pager({ offset, limit, total, onChange }: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit && offset === 0) return null;
  return (
    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-sm text-archive">
      <span>
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </span>
      <div className="flex gap-2">
        <button type="button" className="btn-tertiary" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </button>
        <button type="button" className="btn-tertiary" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
          Next
        </button>
      </div>
    </div>
  );
}

/** One choice of a few, all in view. */
export function Pills<T extends string | number>({ label, options, value, onChange }: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            'rounded-full border px-3 py-1 text-sm font-medium transition-colors',
            focusRing,
            value === o.value
              ? 'border-forest bg-forest text-parchment'
              : 'border-lichen bg-parchment text-ink hover:bg-stone',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

const TONES = {
  good: 'badge-success-subtle',
  warning: 'badge-warning-subtle',
  bad: 'badge-error-subtle',
  info: 'badge-info-subtle',
  plain: 'badge-neutral',
};
export type Tone = keyof typeof TONES;

export function Badge({ tone = 'plain', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={cn(TONES[tone], 'inline-block whitespace-nowrap')}>{children}</span>;
}

const ORGANIZATION_STATUS: Record<string, { label: string; tone: Tone }> = {
  active: { label: 'In use', tone: 'good' },
  suspended: { label: 'Suspended', tone: 'bad' },
  inactive: { label: 'Not in use', tone: 'warning' },
  pending: { label: 'Being set up', tone: 'info' },
};

export function OrganizationStatus({ status }: { status: string }) {
  const { label, tone } = ORGANIZATION_STATUS[status] ?? { label: status, tone: 'plain' as const };
  return <Badge tone={tone}>{label}</Badge>;
}
