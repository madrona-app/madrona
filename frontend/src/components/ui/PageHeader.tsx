import type { ReactNode, Ref } from 'react';
import { ArrowLeft, type LucideIcon } from 'lucide-react';
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';

const backClass =
  'inline-flex items-center gap-1 text-sm text-copper-dark hover:text-ink mb-3 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 print:hidden';

/**
 * What a page is, at its top: the Library's pages and the interlibrary loan pages
 * all start with it, so that what they're called and what they're for is in the same
 * place on each.
 *
 * ``count`` is what's here now ("40 records"), and ``intro`` a sentence on what it's
 * for. ``back`` is the page it's under.
 */
export function PageHeader({ icon: Icon, title, count, intro, back, action, headingRef, className }: {
  icon: LucideIcon;
  title: ReactNode;
  count?: ReactNode;
  intro?: ReactNode;
  back?: { to: string; label: string };
  action?: ReactNode;
  /** For pages that move focus to their heading. */
  headingRef?: Ref<HTMLHeadingElement>;
  className?: string;
}) {
  return (
    <>
      {back && (
        <Link to={back.to} className={backClass}>
          <ArrowLeft size={16} aria-hidden="true" />
          {back.label}
        </Link>
      )}
      <div className={cn('bg-parchment border border-lichen rounded-lg px-4 sm:px-6 py-4 mb-4', className)}>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4 min-w-0 max-w-2xl">
            <div className="p-3 bg-bark/10 rounded-lg shrink-0 print:hidden" aria-hidden="true">
              <Icon size={28} className="text-bark" />
            </div>
            <div className="min-w-0">
              <h1
                className="text-2xl font-semibold text-ink break-words focus:outline-none"
                {...(headingRef && { ref: headingRef, tabIndex: -1 })}
              >
                {title}
              </h1>
              {count && <p className="text-sm text-archive mt-0.5">{count}</p>}
              {intro && <p className="text-sm text-archive mt-0.5">{intro}</p>}
            </div>
          </div>
          {action && <div className="flex flex-wrap gap-2">{action}</div>}
        </div>
      </div>
    </>
  );
}
