/** Pieces the interlibrary loan pages share. */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { focusRing } from './illStyles';

export function PageHeader({ icon: Icon, title, intro, action }: {
  icon: LucideIcon;
  title: string;
  intro?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-4 min-w-0">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><Icon size={28} className="text-bark" /></div>
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold text-ink break-words">{title}</h1>
            {intro && <p className="text-sm text-archive mt-0.5">{intro}</p>}
          </div>
        </div>
        {action}
      </div>
    </div>
  );
}

export function Section({ title, intro, action, children }: {
  title: string;
  intro?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <h2 id={id} className="text-lg font-medium text-ink">{title}</h2>
        {action}
      </div>
      {intro && <div className="text-sm text-archive mb-3">{intro}</div>}
      {children}
    </section>
  );
}

/** A table too wide for the page, where it is: it scrolls by itself, with the keys too. */
export function WideTable({ label, children }: { label: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const area = ref.current;
    if (!area || typeof ResizeObserver === 'undefined') return undefined;
    const watch = new ResizeObserver(() => setWide(area.scrollWidth > area.clientWidth));
    [area, ...area.children].forEach((e) => watch.observe(e));
    return () => watch.disconnect();
  }, []);
  return (
    <div ref={ref} className={`overflow-x-auto rounded ${focusRing}`} {...(wide && { role: 'group', tabIndex: 0, 'aria-label': label })}>
      {children}
    </div>
  );
}

/** A label over its field, with a hint under it: ``children`` gets the ids. */
export function Labelled({ label, hint, className = '', children }: {
  label: string;
  hint?: ReactNode;
  className?: string;
  children: (ids: { id: string; 'aria-describedby'?: string }) => ReactNode;
}) {
  const id = useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">{label}</label>
      {children(hint ? { id, 'aria-describedby': `${id}-hint` } : { id })}
      {hint && <p id={`${id}-hint`} className="text-xs text-archive mt-1">{hint}</p>}
    </div>
  );
}

export function Tick({ label, hint, checked, onChange }: {
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <input id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)}
        aria-describedby={hint ? `${id}-hint` : undefined} className={`h-4 w-4 mt-0.5 ${focusRing}`} />
      <div>
        <label htmlFor={id} className="text-sm text-ink">{label}</label>
        {hint && <p id={`${id}-hint`} className="text-xs text-archive">{hint}</p>}
      </div>
    </div>
  );
}
