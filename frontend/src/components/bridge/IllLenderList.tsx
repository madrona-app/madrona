/**
 * IllLenderList — the libraries to ask for something, in the order they will
 * be: moved up and down, taken out, and added from the directory.
 */
import { useId, useRef, useState } from 'react';
import { ArrowDown, ArrowUp, X } from 'lucide-react';
import type { IllAvailability } from '../../lib/api/ill';
import type { IllLibraryName } from '../../lib/api/illRequests';
import { formatDayShort } from '@/lib/formatters';
import { AVAILABILITY_LABELS } from './illResults';
import { button, fieldClass, focusRing } from './illStyles';

export interface LenderChoice extends IllLibraryName {
  status?: IllAvailability;
  call_number?: string | null;
  location?: string | null;
  preferred?: boolean;
  closed_until?: string | null;
}

const iconButton = `inline-flex items-center justify-center min-h-[44px] min-w-[44px] rounded text-archive hover:text-ink aria-disabled:opacity-40 ${focusRing}`;

export default function IllLenderList({ label, chosen, onChange, choices, empty, addLabel = 'Add a library', ordered = true }: {
  label: string;
  chosen: LenderChoice[];
  onChange: (chosen: LenderChoice[]) => void;
  /** The libraries that can be added: none, and there's no adding. */
  choices?: (IllLibraryName & { outside?: boolean })[];
  empty: string;
  addLabel?: string;
  /** Whether the order matters. */
  ordered?: boolean;
}) {
  const id = useId();
  const [adding, setAdding] = useState('');
  const [said, setSaid] = useState('');
  const listRef = useRef<HTMLOListElement>(null);
  const selectRef = useRef<HTMLSelectElement>(null);
  const left = (choices ?? []).filter((c) => !chosen.some((x) => x.library_id === c.library_id));

  const move = (from: number, to: number) => {
    if (to < 0 || to >= chosen.length) return;
    const next = [...chosen];
    next.splice(to, 0, ...next.splice(from, 1));
    onChange(next);
    setSaid(`${chosen[from].name} is now ${to + 1} of ${chosen.length}`);
  };
  const remove = (at: number) => {
    // The button goes with its row: the next row's takes the focus.
    const rows = listRef.current?.querySelectorAll<HTMLElement>('[data-remove]');
    const neighbour = rows?.[at + 1] ?? rows?.[at - 1] ?? selectRef.current;
    onChange(chosen.filter((_, i) => i !== at));
    setSaid(`${chosen[at].name} taken out`);
    neighbour?.focus();
  };
  const add = () => {
    const library = left.find((c) => c.library_id === adding);
    if (!library) return;
    onChange([...chosen, { library_id: library.library_id, name: library.name, code: library.code }]);
    setAdding('');
    setSaid(`${library.name} added`);
    selectRef.current?.focus();
  };

  return (
    <div role="group" aria-labelledby={`${id}-label`}>
      <p id={`${id}-label`} className="text-sm font-medium text-ink mb-1">{label}</p>
      <p role="status" className="sr-only">{said}</p>
      {chosen.length === 0 && <p className="text-sm text-archive">{empty}</p>}
      <ol ref={listRef} className="divide-y divide-lichen">
        {chosen.map((c, i) => (
          <li key={c.library_id} className="flex items-center gap-2 text-sm">
            {ordered && <span className="w-6 text-archive" aria-hidden="true">{i + 1}</span>}
            <span className="flex-1 min-w-0 py-1 text-ink">
              {c.name}
              <span className="block text-xs text-archive">
                {[
                  c.status && AVAILABILITY_LABELS[c.status], c.call_number, c.preferred && 'Preferred',
                  c.closed_until && `Closed until ${formatDayShort(c.closed_until)}`,
                ].filter(Boolean).join(' · ')}
              </span>
            </span>
            {ordered && (
              <>
                <button type="button" className={iconButton} aria-label={`Ask ${c.name} sooner`} aria-disabled={i === 0 || undefined}
                  onClick={() => move(i, i - 1)}><ArrowUp size={16} aria-hidden="true" /></button>
                <button type="button" className={iconButton} aria-label={`Ask ${c.name} later`}
                  aria-disabled={i === chosen.length - 1 || undefined} onClick={() => move(i, i + 1)}><ArrowDown size={16} aria-hidden="true" /></button>
              </>
            )}
            <button type="button" data-remove className={iconButton} aria-label={`Take out ${c.name}`} onClick={() => remove(i)}>
              <X size={16} aria-hidden="true" />
            </button>
          </li>
        ))}
      </ol>
      {choices && (
        <div className="mt-2">
          <label htmlFor={`${id}-add`} className="block text-sm text-ink mb-1">{addLabel}</label>
          <div className="flex flex-wrap gap-2">
            <select id={`${id}-add`} ref={selectRef} value={adding} onChange={(e) => setAdding(e.target.value)}
              className={`${fieldClass} flex-1 min-w-[12rem]`}>
              <option value="">Choose one</option>
              {left.map((c) => <option key={c.library_id} value={c.library_id}>{c.outside ? `${c.name} (outside the group)` : c.name}</option>)}
            </select>
            <button type="button" className={button.secondary} aria-disabled={!adding || undefined} onClick={add}>Add</button>
          </div>
        </div>
      )}
    </div>
  );
}
