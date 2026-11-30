import { formatNumber } from '@/lib/formatters';
import type { LibraryFacetBucket } from '../../lib/api/library';

/** Values with their counts; a chosen value no longer among the counts still shows, so it can be cleared. */
export function FacetGroup({ id, label, buckets, chosen, onToggle }: {
  id: string;
  label: string;
  buckets: LibraryFacetBucket[];
  chosen: string[];
  onToggle: (value: string) => void;
}) {
  const shown: { value: string; count: number | null }[] = buckets.map((b) => ({ value: b.value, count: b.count }));
  for (const v of chosen) if (!shown.some((b) => b.value === v)) shown.push({ value: v, count: null });
  if (shown.length === 0) return null;
  return (
    <fieldset>
      <legend className="text-sm font-medium text-ink mb-1">{label}</legend>
      <ul className="space-y-1">
        {shown.map((b, i) => (
          <li key={b.value} className="flex items-start gap-2">
            <input
              type="checkbox"
              id={`${id}-${i}`}
              checked={chosen.includes(b.value)}
              onChange={() => onToggle(b.value)}
              className="h-4 w-4 mt-0.5"
            />
            {/* One text node, so the accessible name is exactly what is shown. */}
            <label htmlFor={`${id}-${i}`} className="text-sm text-ink">
              {b.count != null ? `${b.value} (${formatNumber(b.count)})` : b.value}
            </label>
          </li>
        ))}
      </ul>
    </fieldset>
  );
}
