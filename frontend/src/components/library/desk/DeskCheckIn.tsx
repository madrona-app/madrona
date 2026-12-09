/**
 * DeskCheckIn — take copies back at the loan desk with a scanner, one after
 * another: what came of each is listed, with what to do about it (a hold
 * wants it, so it goes to the hold shelf; it was late and was fined).
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { checkInLibraryCopy } from '../../../lib/api/library';
import { button, fieldClass } from '../libraryStyles';
import DeskLog from './DeskLog';
import { backOutcome } from './deskText';
import { useDeskLog } from './useDeskLog';

export default function DeskCheckIn({ orgId, onBack }: { orgId: string; onBack: () => void }) {
  const uid = useId();
  const [barcode, setBarcode] = useState('');
  const { entries, scan } = useDeskLog();
  const ref = useRef<HTMLInputElement>(null);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const code = barcode.trim();
    ref.current?.focus();
    if (!code) return;
    setBarcode('');
    scan(code, async () => {
      const loan = await checkInLibraryCopy(orgId, { barcode: code });
      onBack();
      return backOutcome(loan);
    });
  };

  return (
    <section aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4">
      <h2 id={`${uid}-title`} className="text-lg font-medium text-ink mb-3">Check in</h2>
      <form onSubmit={submit} noValidate aria-labelledby={`${uid}-title`}>
        <label htmlFor={`${uid}-barcode`} className="block text-sm font-medium text-ink mb-1">Copy’s barcode</label>
        <div className="flex flex-wrap gap-2">
          <input
            id={`${uid}-barcode`} ref={ref} value={barcode} onChange={(e) => setBarcode(e.target.value)} maxLength={100} autoComplete="off"
            aria-describedby={`${uid}-hint`} className={`${fieldClass} flex-1 basis-40`}
          />
          <button type="submit" className={button.secondary}>Check in</button>
        </div>
        <p id={`${uid}-hint`} className="text-sm text-archive mt-1">Scan each copy that comes back.</p>
      </form>
      <DeskLog label="Just checked in" entries={entries} base={`/organizations/${orgId}/library`} />
    </section>
  );
}
