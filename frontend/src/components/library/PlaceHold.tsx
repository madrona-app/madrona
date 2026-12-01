/**
 * PlaceHold — place a hold at the desk: for a patron (given, or by card
 * number) on a title (given, or by a copy's barcode), on any copy or one
 * copy only, and the day after which it is no longer needed if there is one.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { placeLibraryHold, type LibraryHold, type LibraryHoldPlacement } from '../../lib/api/library';
import { today } from '../../lib/libraryDates';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

interface Props {
  orgId: string;
  /** The patron it is for; without one, the desk scans their card. */
  patron?: { patron_id: string; display_name: string } | null;
  /** The title it is on, with its copies to choose one of; without one, the desk scans a copy. */
  record?: { bib_record_id: string; title: string; copies: { item_id: string; label: string }[] } | null;
  onPlaced: (hold: LibraryHold) => void;
  /** The form's heading. */
  title?: string;
  /** Inside a workspace section: no card of its own, an h3 heading, and a Cancel. */
  embedded?: boolean;
  onCancel?: () => void;
}

export default function PlaceHold({ orgId, patron, record, onPlaced, title = 'Place a hold', embedded = false, onCancel }: Props) {
  const uid = useId();
  const [card, setCard] = useState('');
  const [barcode, setBarcode] = useState('');
  const [copyOnly, setCopyOnly] = useState(false);
  const [copyId, setCopyId] = useState('');
  const [neededBy, setNeededBy] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const cardRef = useRef<HTMLInputElement>(null);
  const barcodeRef = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!patron && !card.trim()) {
      setError('Enter the patron’s card number.');
      cardRef.current?.focus();
      return;
    }
    if (!record && !barcode.trim()) {
      setError('Enter the barcode of a copy of the title.');
      barcodeRef.current?.focus();
      return;
    }
    const who = patron ? { patron_id: patron.patron_id } : { card_number: card.trim() };
    const what = record
      ? (copyId ? { item_id: copyId, item_level: true } : { bib_record_id: record.bib_record_id })
      : { barcode: barcode.trim(), item_level: copyOnly };
    setSaving(true);
    try {
      const hold = await placeLibraryHold(orgId, { ...who, ...what, expires_on: neededBy || null } as LibraryHoldPlacement);
      setBarcode('');
      setCopyOnly(false);
      setCopyId('');
      setNeededBy('');
      if (!patron) setCard('');
      onPlaced(hold);
      (patron ? barcodeRef : cardRef).current?.focus();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form
      onSubmit={(e) => void submit(e)}
      noValidate
      aria-labelledby={`${uid}-title`}
      className={embedded ? 'border-t border-lichen pt-4 mt-4' : 'bg-parchment border border-lichen rounded-lg px-6 py-4'}
    >
      {embedded
        ? <h3 id={`${uid}-title`} className="text-base font-medium text-forest mb-3">{title}</h3>
        : <h2 id={`${uid}-title`} className="text-lg font-medium text-ink mb-3">{title}</h2>}
      {error && <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        {!patron && (
          <div>
            <label htmlFor={`${uid}-card`} className="block text-sm font-medium text-ink mb-1">Card number</label>
            <input id={`${uid}-card`} ref={cardRef} value={card} onChange={(e) => setCard(e.target.value)} autoComplete="off" className={fieldClass} />
          </div>
        )}
        {!record ? (
          <div>
            <label htmlFor={`${uid}-barcode`} className="block text-sm font-medium text-ink mb-1">Barcode of a copy</label>
            <input id={`${uid}-barcode`} ref={barcodeRef} value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off" aria-describedby={`${uid}-barcode-hint`} className={fieldClass} />
            <p id={`${uid}-barcode-hint`} className="text-xs text-archive mt-1">The hold is on its title: the first copy back fills it.</p>
            <div className="flex items-start gap-2 mt-2">
              <input id={`${uid}-only`} type="checkbox" checked={copyOnly} onChange={(e) => setCopyOnly(e.target.checked)} className="mt-1" />
              <label htmlFor={`${uid}-only`} className="text-sm text-ink">This copy only (a volume of a set, a particular copy)</label>
            </div>
          </div>
        ) : record.copies.length > 1 && (
          <div>
            <label htmlFor={`${uid}-copy`} className="block text-sm font-medium text-ink mb-1">Copy</label>
            <select id={`${uid}-copy`} value={copyId} onChange={(e) => setCopyId(e.target.value)} className={fieldClass}>
              <option value="">Any copy: the first back</option>
              {record.copies.map((c) => <option key={c.item_id} value={c.item_id}>{c.label}, this copy only</option>)}
            </select>
          </div>
        )}
        <div>
          <label htmlFor={`${uid}-needed`} className="block text-sm font-medium text-ink mb-1">Not needed after (optional)</label>
          <input id={`${uid}-needed`} type="date" value={neededBy} min={today()} onChange={(e) => setNeededBy(e.target.value)} className={fieldClass} />
        </div>
      </div>
      <div className="flex flex-wrap gap-2 mt-4">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>{saving ? 'Placing…' : 'Place hold'}</button>
        {onCancel && <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>}
      </div>
    </form>
  );
}
