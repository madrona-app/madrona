/**
 * PatronBlocks — a patron's blocks, on their page: those in force or to come,
 * then those that ended or were lifted. While a block is in force the patron
 * cannot borrow, renew, place holds or reading-room requests, be signed in to
 * the reading room or be handed anything; what they already have can still
 * be returned.
 *
 * Seeing blocks takes library.patrons.view (the page needs it anyway);
 * adding, changing, lifting and deleting them library.patrons.edit. A block's
 * reason is for staff only; its message is what the patron is told, and the
 * desk sees it when the block stops them. Lifting ends a block at once
 * and keeps it as the patron's record; deleting is for one put on by mistake.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Ban } from 'lucide-react';
import {
  createLibraryPatronBlock,
  deleteLibraryPatronBlock,
  getLibraryPatronBlocks,
  libraryDeskPatronKey,
  liftLibraryPatronBlock,
  updateLibraryPatronBlock,
  type LibraryPatronBlock,
  type LibraryPatronBlockInput,
} from '../../lib/api/library';
import { formatDateShort } from '@/lib/formatters';
import { useAccessibleModal, getModalAriaProps } from '../../hooks/useAccessibleModal';
import { ModalPortal } from '../ModalPortal';
import ConfirmDialog from '../ConfirmDialog';
import { today } from '../../lib/libraryDates';
import { BLOCK_STATE_LABELS, blockPeriod, isCurrent, liftedLine } from './blockLabels';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

interface Draft {
  reason: string;
  message: string;
  starts_on: string;
  ends_on: string;
}

const toDraft = (b: LibraryPatronBlock | null): Draft => ({
  reason: b?.reason ?? '',
  message: b?.message ?? '',
  starts_on: b?.starts_on ?? today(),
  ends_on: b?.ends_on ?? '',
});

const toInput = (d: Draft): LibraryPatronBlockInput => ({
  reason: d.reason.trim() || null,
  message: d.message.trim() || null,
  starts_on: d.starts_on || null,
  ends_on: d.ends_on || null,
});

function BlockForm({ block, patronName, onSave, onCancel }: {
  block: LibraryPatronBlock | null;
  patronName: string;
  onSave: (input: LibraryPatronBlockInput) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(() => toDraft(block));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  const set = (field: keyof Draft) => (value: string) => setDraft((d) => ({ ...d, [field]: value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.reason.trim()) {
      setError('Say why the patron is blocked.');
      reasonRef.current?.focus();
      return;
    }
    if (!draft.starts_on) {
      setError('Choose the first day of the block.');
      return;
    }
    if (draft.ends_on && draft.ends_on < draft.starts_on) {
      setError('The block cannot end before it starts.');
      return;
    }
    setSaving(true);
    try {
      await onSave(toInput(draft));
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <form
      noValidate
      onSubmit={(e) => void submit(e)}
      aria-label={block ? 'Change block' : `Block ${patronName}`}
      className="border border-lichen rounded-lg p-4 mb-4 space-y-4"
    >
      {error && (
        <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      <div>
        <label htmlFor={`${id}-reason`} className="block text-sm font-medium text-ink mb-1">Reason</label>
        <textarea
          id={`${id}-reason`}
          ref={reasonRef}
          rows={2}
          maxLength={2000}
          value={draft.reason}
          onChange={(e) => set('reason')(e.target.value)}
          aria-describedby={`${id}-reason-hint`}
          className={fieldClass}
        />
        <p id={`${id}-reason-hint`} className="text-xs text-archive mt-1">For staff only; never shown to the patron.</p>
      </div>
      <div>
        <label htmlFor={`${id}-message`} className="block text-sm font-medium text-ink mb-1">Message to the patron (optional)</label>
        <textarea
          id={`${id}-message`}
          rows={2}
          maxLength={1000}
          value={draft.message}
          onChange={(e) => set('message')(e.target.value)}
          aria-describedby={`${id}-message-hint`}
          className={fieldClass}
        />
        <p id={`${id}-message-hint`} className="text-xs text-archive mt-1">
          What they are told. The desk sees it when the block stops them.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-starts`} className="block text-sm font-medium text-ink mb-1">First day</label>
          <input id={`${id}-starts`} type="date" value={draft.starts_on} onChange={(e) => set('starts_on')(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${id}-ends`} className="block text-sm font-medium text-ink mb-1">Last day</label>
          <input
            id={`${id}-ends`}
            type="date"
            value={draft.ends_on}
            onChange={(e) => set('ends_on')(e.target.value)}
            aria-describedby={`${id}-ends-hint`}
            className={fieldClass}
          />
          <p id={`${id}-ends-hint`} className="text-xs text-archive mt-1">Leave empty if it has no end date.</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : block ? 'Save block' : 'Block patron'}
        </button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

function LiftDialog({ block, onClose, onLift }: {
  block: LibraryPatronBlock;
  onClose: () => void;
  onLift: (reason: string) => void;
}) {
  const uid = useId();
  const [reason, setReason] = useState('');
  const { modalRef, titleId, descriptionId } = useAccessibleModal({ isOpen: true, onClose, titlePrefix: 'lift-block' });
  const upcoming = block.state === 'upcoming';
  return (
    <ModalPortal>
      {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- backdrop click-to-dismiss; Escape closes via useAccessibleModal */}
      <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-ink/50" data-modal-layer="1000" onClick={onClose}>
        {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
        <div
          ref={modalRef}
          {...getModalAriaProps(titleId, descriptionId)}
          className="bg-parchment rounded-lg max-w-[500px] w-[90%] shadow-xl"
          onClick={(e) => e.stopPropagation()}
        >
          <form onSubmit={(e) => { e.preventDefault(); onLift(reason.trim()); }}>
            <div className="px-6 py-5 border-b border-lichen">
              <h2 id={titleId} className="m-0 text-lg font-semibold text-ink">{upcoming ? 'Call off this block?' : 'Lift this block?'}</h2>
              <p id={descriptionId} className="text-sm text-archive mt-1">
                {upcoming
                  ? 'It will not start. It stays on the patron’s record as lifted.'
                  : 'It ends now, so they can place requests again. It stays on the patron’s record as lifted.'}
              </p>
            </div>
            <div className="px-6 py-5">
              <label htmlFor={`${uid}-reason`} className="block text-sm font-medium text-ink mb-1">Why (optional)</label>
              <input id={`${uid}-reason`} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} className={fieldClass} />
            </div>
            <div className="px-6 py-4 border-t border-lichen flex justify-end gap-3">
              <button type="button" onClick={onClose} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Keep the block</button>
              <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`}>{upcoming ? 'Call it off' : 'Lift block'}</button>
            </div>
          </form>
        </div>
      </div>
    </ModalPortal>
  );
}

function BlockEntry({ block, canEdit, onEdit, onLift, onDelete }: {
  block: LibraryPatronBlock;
  canEdit: boolean;
  onEdit: () => void;
  onLift: () => void;
  onDelete: () => void;
}) {
  const current = isCurrent(block);
  const lifted = liftedLine(block);
  const badge = block.state === 'in_force'
    ? 'bg-semantic-error/10 text-semantic-error border-semantic-error/30'
    : block.state === 'upcoming' ? 'bg-copper/10 text-copper-dark border-copper/30' : 'bg-lichen/30 text-archive border-lichen';
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <p className="text-sm">
            <span className={`inline-block px-2 py-0.5 mr-2 rounded border text-xs font-medium ${badge}`}>
              {BLOCK_STATE_LABELS[block.state]}
            </span>
            <span className="text-ink">{blockPeriod(block)}</span>
          </p>
          <p className="text-sm text-ink whitespace-pre-line">{block.reason}</p>
          {block.message && (
            <p className="text-sm text-archive whitespace-pre-line">
              <span className="font-medium text-ink">Told to the patron:</span> {block.message}
            </p>
          )}
          <p className="text-xs text-archive">
            Added {formatDateShort(block.created_at)}{block.created_by ? ` by ${block.created_by}` : ''}
            {lifted && <>{' · '}{lifted}{block.lift_reason ? `: ${block.lift_reason}` : ''}</>}
          </p>
        </div>
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            {current && (
              <>
                <button type="button" onClick={onEdit} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Change</button>
                <button type="button" onClick={onLift} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>
                  {block.state === 'upcoming' ? 'Call off' : 'Lift'}
                </button>
              </>
            )}
            {block.state === 'ended' && (
              <button type="button" onClick={onEdit} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Change</button>
            )}
            <button type="button" onClick={onDelete} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>Delete</button>
          </div>
        )}
      </div>
    </li>
  );
}

export default function PatronBlocks({ orgId, patronId, patronName, canEdit }: {
  orgId: string;
  patronId: string;
  patronName: string;
  canEdit: boolean;
}) {
  const queryClient = useQueryClient();
  const key = ['library-patron-blocks', orgId, patronId];
  const { data, isLoading, error } = useQuery({ queryKey: key, queryFn: () => getLibraryPatronBlocks(orgId, patronId) });
  // null: no form; 'new': adding; a block: changing it.
  const [editing, setEditing] = useState<LibraryPatronBlock | 'new' | null>(null);
  const [lifting, setLifting] = useState<LibraryPatronBlock | null>(null);
  const [deleting, setDeleting] = useState<LibraryPatronBlock | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const [failure, setFailure] = useState('');

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: key });
    // The patron's own "blocked" and the lists that show it.
    void queryClient.invalidateQueries({ queryKey: ['library-patron', orgId, patronId] });
    void queryClient.invalidateQueries({ queryKey: ['library-patrons', orgId] });
    void queryClient.invalidateQueries({ queryKey: ['library-requests', orgId] });
    void queryClient.invalidateQueries({ queryKey: libraryDeskPatronKey(orgId, patronId) });
  };

  const save = async (input: LibraryPatronBlockInput) => {
    const block = editing === 'new' || editing === null ? null : editing;
    if (block) await updateLibraryPatronBlock(orgId, patronId, block.block_id, input);
    else await createLibraryPatronBlock(orgId, patronId, input);
    setEditing(null);
    setAnnouncement(block ? 'Block saved.' : `${patronName} is blocked.`);
    refresh();
  };

  const lift = async (block: LibraryPatronBlock, reason: string) => {
    setLifting(null);
    setFailure('');
    try {
      await liftLibraryPatronBlock(orgId, patronId, block.block_id, reason || null);
      setAnnouncement(block.state === 'upcoming' ? 'Block called off.' : 'Block lifted.');
      refresh();
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const remove = async (block: LibraryPatronBlock) => {
    setDeleting(null);
    setFailure('');
    try {
      await deleteLibraryPatronBlock(orgId, patronId, block.block_id);
      setAnnouncement('Block deleted.');
      refresh();
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const blocks = data?.items ?? [];
  return (
    <div>
      <div className="flex flex-wrap items-center justify-end gap-3 mb-3">
        {canEdit && editing === null && (
          <button type="button" onClick={() => setEditing('new')} className={`btn btn-secondary min-h-[44px] flex items-center gap-2 ${focusRing}`}>
            <Ban size={18} aria-hidden="true" />
            Block patron
          </button>
        )}
      </div>
      <p className="text-sm text-archive mb-3">
        While a block is in force the patron can&apos;t borrow, renew, place holds or reading-room requests, be signed in to the reading room or be handed anything; what they have can still be returned.
      </p>
      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
      {failure && <p role="alert" className="mb-3 text-sm text-semantic-error">{failure}</p>}
      {editing !== null && (
        <BlockForm
          key={editing === 'new' ? 'new' : editing.block_id}
          block={editing === 'new' ? null : editing}
          patronName={patronName}
          onSave={save}
          onCancel={() => setEditing(null)}
        />
      )}
      {isLoading ? (
        <p className="text-sm text-archive">Loading blocks…</p>
      ) : error ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load blocks: {(error as Error).message}</p>
      ) : blocks.length === 0 ? (
        <p className="text-sm text-archive">No blocks.</p>
      ) : (
        <ul className="divide-y divide-lichen" aria-label={`Blocks on ${patronName}`}>
          {blocks.map((b) => (
            <BlockEntry
              key={b.block_id}
              block={b}
              canEdit={canEdit}
              onEdit={() => setEditing(b)}
              onLift={() => setLifting(b)}
              onDelete={() => setDeleting(b)}
            />
          ))}
        </ul>
      )}
      {lifting && <LiftDialog block={lifting} onClose={() => setLifting(null)} onLift={(r) => void lift(lifting, r)} />}
      <ConfirmDialog
        isOpen={deleting !== null}
        onClose={() => setDeleting(null)}
        onConfirm={() => { if (deleting) void remove(deleting); }}
        title="Delete this block?"
        message="Only for a block put on by mistake: lift a block that was meant, so the patron's record keeps it. Their history keeps only that a block was added and removed, by whom and when."
        confirmText="Delete block"
        confirmStyle="danger"
      />
    </div>
  );
}
