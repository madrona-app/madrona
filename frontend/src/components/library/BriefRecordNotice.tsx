/**
 * BriefRecordNotice — on a record made at the loan desk (``needs_cataloging``):
 * it is a brief record, hidden from the public catalog; once catalogued,
 * staff mark it so, and choose whether the public catalog shows it now.
 * Clearing the flag is its own change; showing the record goes through the
 * record's form (``onShow``), so the form's next save keeps it shown.
 */
import { useId, useState } from 'react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { updateBibRecord } from '../../lib/api/library';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

interface Props {
  orgId: string;
  recordId: string;
  canEdit: boolean;
  /** The flag is cleared. */
  onCatalogued: () => void;
  /** Show the record in the public catalog, through the record's form. */
  onShow: () => void;
}

export default function BriefRecordNotice({ orgId, recordId, canEdit, onCatalogued, onShow }: Props) {
  const id = useId();
  const [show, setShow] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const done = async () => {
    setSaving(true);
    setError('');
    try {
      await updateBibRecord(orgId, recordId, { needs_cataloging: false });
      if (show) onShow();
      onCatalogued();
    } catch (err) {
      setError(`It could not be marked catalogued: ${getFriendlyErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-labelledby={`${id}-title`} className="mb-4 p-4 rounded-lg bg-semantic-warning/10 border border-semantic-warning/30 space-y-2">
      <h2 id={`${id}-title`} className="text-base font-semibold text-ink">A brief record from the loan desk</h2>
      <p className="text-sm text-ink">
        It was added quickly so the copy could be lent, and is hidden from the public catalog until it is catalogued.
        {canEdit ? ' Catalogue it, then mark it done.' : ''}
      </p>
      {canEdit && (
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-sm text-ink">
            <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />
            Show it in the public catalog
          </label>
          <button type="button" onClick={() => void done()} disabled={saving}
            className={`px-3 py-2 text-sm bg-bark text-parchment rounded-lg hover:bg-copper-dark disabled:opacity-60 ${focusRing}`}>
            {saving ? 'Saving…' : 'Mark catalogued'}
          </button>
        </div>
      )}
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
    </section>
  );
}
