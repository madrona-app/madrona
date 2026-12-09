/** How far a request has got, as the steps it goes through. */
import { Check, Circle } from 'lucide-react';

export function IllStages({ stages, at }: { stages: readonly string[]; at: number | null }) {
  if (at === null) return null;
  return (
    <ol aria-label="How far it has got" className="flex flex-col gap-x-6 gap-y-2 mb-4 text-sm sm:flex-row sm:flex-wrap">
      {stages.map((stage, i) => {
        const reached = i <= at;
        const Icon = reached ? Check : Circle;
        return (
          <li key={stage} aria-current={i === at ? 'step' : undefined}
            className={`flex items-center gap-1.5 ${i === at ? 'font-semibold text-ink' : 'text-archive'}`}>
            <Icon size={16} aria-hidden="true" className={reached ? 'text-semantic-success' : ''} />
            {stage}{reached && i < at && <span className="sr-only"> (done)</span>}
          </li>
        );
      })}
    </ol>
  );
}
