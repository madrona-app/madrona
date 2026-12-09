import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  addBibHolding,
  addBibItem,
  deleteBibHolding,
  deleteBibItem,
  getLibraryTypes,
  getShelvingLocations,
  ITEM_FLAGS,
  ITEM_STATUSES,
  itemStatusLabel,
  updateBibHolding,
  updateBibItem,
  type BibHolding,
  type BibHoldingInput,
  type BibItem,
  type BibItemInput,
  type ItemFlag,
  type ItemStatus,
  type LibraryType,
  type ShelvingLocation,
} from '../../lib/api/library';
import { formatDateShort } from '../../lib/formatters';
import ConfirmDialog from '../ConfirmDialog';
import { SlideOver } from '../ui/SlideOver';
import { AddArea } from './AddArea';
import { LibraryMedia } from './LibraryMedia';
import { holdingLabel, itemLabel } from './labels';
import { parseMoney } from './fineText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

const orNull = (s: string) => (s.trim() ? s.trim() : null);

function TextField({
  id, label, value, onChange, multiline, inputRef, hint,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (v: string) => void;
  multiline?: boolean;
  inputRef?: React.Ref<HTMLInputElement>;
  hint?: string;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">{label}</label>
      {hint && <p id={`${id}-hint`} className="text-xs text-archive mb-1">{hint}</p>}
      {multiline ? (
        <textarea id={id} rows={2} value={value} onChange={(e) => onChange(e.target.value)} className={fieldClass} />
      ) : (
        <input
          id={id}
          ref={inputRef}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={hint ? `${id}-hint` : undefined}
          autoComplete="off"
          className={fieldClass}
        />
      )}
    </div>
  );
}

function FormShell({
  heading, headingLevel, headingId, error, onSubmit, onCancel, submitText, cancelLabel, children,
}: {
  heading: string;
  headingLevel: 'h3' | 'h4';
  headingId: string;
  error: string;
  onSubmit: (e: FormEvent) => void;
  onCancel?: () => void;
  submitText: string;
  cancelLabel?: string;
  children: ReactNode;
}) {
  const Heading = headingLevel;
  return (
    <form noValidate onSubmit={onSubmit} aria-labelledby={headingId} className="border-t border-lichen pt-4 mt-4 space-y-3">
      <Heading id={headingId} className="text-base font-medium text-forest">{heading}</Heading>
      {error && (
        <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">{children}</div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={`btn btn-primary min-h-[44px] ${focusRing}`}>{submitText}</button>
        {onCancel && (
          <button type="button" onClick={onCancel} aria-label={cancelLabel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}

// ============================================================================
// Holding form
// ============================================================================

type HoldingDraft = {
  location_id: string;
  call_number: string;
  holdings_statement: string;
  shelving_notes: string;
  public_note: string;
  staff_note: string;
  suppressed: boolean;
};

const emptyHolding: HoldingDraft = {
  location_id: '', call_number: '', holdings_statement: '', shelving_notes: '', public_note: '', staff_note: '',
  suppressed: false,
};

function holdingDraft(h: BibHolding): HoldingDraft {
  return {
    location_id: h.location_id ?? '',
    call_number: h.call_number ?? '',
    holdings_statement: h.holdings_statement ?? '',
    shelving_notes: h.shelving_notes ?? '',
    public_note: h.public_note ?? '',
    staff_note: h.staff_note ?? '',
    suppressed: !!h.suppressed,
  };
}

function holdingInput(d: HoldingDraft): BibHoldingInput {
  return {
    location_id: d.location_id || null,
    call_number: orNull(d.call_number),
    holdings_statement: orNull(d.holdings_statement),
    shelving_notes: orNull(d.shelving_notes),
    public_note: orNull(d.public_note),
    staff_note: orNull(d.staff_note),
    suppressed: d.suppressed,
  };
}

function HoldingForm({
  orgId, heading, initial, submitText, onSave, onCancel, cancelLabel, focusOnMount, currentLocation,
}: {
  orgId: string;
  heading: string;
  initial: HoldingDraft;
  submitText: string;
  onSave: (input: BibHoldingInput) => Promise<void>;
  onCancel?: () => void;
  cancelLabel?: string;
  focusOnMount?: boolean;
  currentLocation?: { id: string; name: string | null };
}) {
  const id = useId();
  const [draft, setDraft] = useState<HoldingDraft>(initial);
  const [error, setError] = useState('');
  const firstRef = useRef<HTMLSelectElement>(null);
  const { data: locations } = useQuery({
    queryKey: ['library-locations', orgId],
    queryFn: () => getShelvingLocations(orgId),
  });

  useEffect(() => {
    if (focusOnMount) firstRef.current?.focus();
  }, [focusOnMount]);

  const set = (key: Exclude<keyof HoldingDraft, 'suppressed'>) => (v: string) => setDraft((d) => ({ ...d, [key]: v }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    try {
      await onSave(holdingInput(draft));
      if (!onCancel) setDraft(emptyHolding);
    } catch (err) {
      setError(`Could not save the holding: ${(err as Error).message}`);
    }
  };

  const locationItems = locations?.items ?? [];
  const showCurrent = currentLocation && !locationItems.some((l) => l.location_id === currentLocation.id);

  return (
    <FormShell
      heading={heading}
      headingLevel="h3"
      headingId={`${id}-heading`}
      error={error}
      onSubmit={(e) => void submit(e)}
      onCancel={onCancel}
      cancelLabel={cancelLabel}
      submitText={submitText}
    >
      <div>
        <label htmlFor={`${id}-location`} className="block text-sm font-medium text-ink mb-1">Shelving location</label>
        <select
          id={`${id}-location`}
          ref={firstRef}
          value={draft.location_id}
          onChange={(e) => set('location_id')(e.target.value)}
          className={fieldClass}
        >
          <option value="">No shelving location</option>
          {showCurrent && <option value={currentLocation.id}>{currentLocation.name ?? 'Current location'}</option>}
          {locationItems.map((l) => (
            <option key={l.location_id} value={l.location_id}>{l.code ? `${l.path} (${l.code})` : l.path}</option>
          ))}
        </select>
      </div>
      <TextField id={`${id}-call`} label="Local call number" value={draft.call_number} onChange={set('call_number')} />
      <TextField
        id={`${id}-statement`}
        label="Holdings statement"
        hint="What is held, for example v.1–12, 1956–1968."
        value={draft.holdings_statement}
        onChange={set('holdings_statement')}
      />
      <TextField id={`${id}-shelving`} label="Shelving notes" value={draft.shelving_notes} onChange={set('shelving_notes')} multiline />
      <TextField id={`${id}-public`} label="Public note" value={draft.public_note} onChange={set('public_note')} multiline />
      <TextField id={`${id}-staff`} label="Staff note" value={draft.staff_note} onChange={set('staff_note')} multiline />
      <div className="flex items-start gap-2">
        <input
          type="checkbox"
          id={`${id}-suppressed`}
          checked={draft.suppressed}
          onChange={(e) => setDraft((d) => ({ ...d, suppressed: e.target.checked }))}
          aria-describedby={`${id}-suppressed-hint`}
          className="h-4 w-4 mt-1"
        />
        <div>
          <label htmlFor={`${id}-suppressed`} className="text-sm text-ink">Hide this holding from the public catalog</label>
          <p id={`${id}-suppressed-hint`} className="text-xs text-archive">The record stays in the catalog; this holding and its copies don&apos;t show.</p>
        </div>
      </div>
    </FormShell>
  );
}

// ============================================================================
// Item form
// ============================================================================

type FlagDraft = { set: boolean; on: string; reason: string };

type ItemDraft = {
  location_id: string;
  temporary_location_id: string;
  call_number: string;
  material_type_id: string;
  loan_type_id: string;
  temporary_loan_type_id: string;
  barcode: string;
  copy_number: string;
  enumeration: string;
  chronology: string;
  status: ItemStatus;
  condition_note: string;
  replacement_cost: string;
  flags: Record<ItemFlag, FlagDraft>;
};

const flagDrafts = (from?: BibItem) => Object.fromEntries(ITEM_FLAGS.map((f) => [f.value, {
  set: from ? from[f.value] : false,
  on: (from && from[`${f.value}_on`]) ?? '',
  reason: (from && from[`${f.value}_reason`]) ?? '',
}])) as Record<ItemFlag, FlagDraft>;

const emptyItem: ItemDraft = {
  location_id: '', temporary_location_id: '', call_number: '',
  material_type_id: '', loan_type_id: '', temporary_loan_type_id: '',
  barcode: '', copy_number: '', enumeration: '', chronology: '', status: 'available', condition_note: '',
  replacement_cost: '', flags: flagDrafts(),
};

/** Today in the person's own time zone, as a date input wants it. */
function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** A calendar date ("2019-05-02") for display, read as that day wherever the reader is. */
function formatDay(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  return formatDateShort(new Date(y, m - 1, d));
}

function itemDraft(i: BibItem): ItemDraft {
  return {
    location_id: i.location_id ?? '',
    temporary_location_id: i.temporary_location_id ?? '',
    call_number: i.call_number ?? '',
    material_type_id: i.material_type_id ?? '',
    loan_type_id: i.loan_type_id ?? '',
    temporary_loan_type_id: i.temporary_loan_type_id ?? '',
    barcode: i.barcode ?? '',
    copy_number: i.copy_number ?? '',
    enumeration: i.enumeration ?? '',
    chronology: i.chronology ?? '',
    status: i.status,
    condition_note: i.condition_note ?? '',
    replacement_cost: i.replacement_cost ?? '',
    flags: flagDrafts(i),
  };
}

function itemInput(d: ItemDraft): BibItemInput {
  const input: BibItemInput = {
    location_id: d.location_id || null,
    temporary_location_id: d.temporary_location_id || null,
    call_number: orNull(d.call_number),
    material_type_id: d.material_type_id || null,
    loan_type_id: d.loan_type_id || null,
    temporary_loan_type_id: d.temporary_loan_type_id || null,
    barcode: orNull(d.barcode),
    copy_number: orNull(d.copy_number),
    enumeration: orNull(d.enumeration),
    chronology: orNull(d.chronology),
    status: d.status,
    condition_note: orNull(d.condition_note),
    replacement_cost: d.replacement_cost.trim() ? parseMoney(d.replacement_cost) : null,
  };
  for (const { value } of ITEM_FLAGS) {
    const flag = d.flags[value];
    input[value] = flag.set;
    // A cleared flag loses its date and reason; the server clears them.
    if (flag.set) {
      input[`${value}_on`] = flag.on || null;
      input[`${value}_reason`] = orNull(flag.reason);
    }
  }
  return input;
}

function ItemFlagsFields({
  id, flags, onChange,
}: {
  id: string;
  flags: Record<ItemFlag, FlagDraft>;
  onChange: (flag: ItemFlag, next: FlagDraft) => void;
}) {
  return (
    <fieldset className="sm:col-span-2 border border-lichen rounded-lg p-3">
      <legend className="px-1 text-sm font-medium text-ink">Flags</legend>
      <p className="text-xs text-archive mb-2">They hold whatever the status says. Reasons are for staff.</p>
      <div className="space-y-3">
        {ITEM_FLAGS.map((f) => {
          const flag = flags[f.value];
          const fid = `${id}-flag-${f.value}`;
          return (
            <div key={f.value}>
              <div className="flex items-start gap-2">
                <input
                  type="checkbox"
                  id={fid}
                  checked={flag.set}
                  onChange={(e) => onChange(f.value, e.target.checked
                    ? { ...flag, set: true, on: flag.on || localToday() }
                    : { ...flag, set: false })}
                  aria-describedby={`${fid}-hint`}
                  className="h-4 w-4 mt-1"
                />
                <div>
                  <label htmlFor={fid} className="text-sm text-ink">{f.label}</label>
                  <p id={`${fid}-hint`} className="text-xs text-archive">{f.hint}</p>
                </div>
              </div>
              {flag.set && (
                <div className="grid gap-3 sm:grid-cols-2 mt-2 ml-6">
                  <div>
                    <label htmlFor={`${fid}-on`} className="block text-sm font-medium text-ink mb-1">{f.dateLabel}</label>
                    <p id={`${fid}-on-hint`} className="text-xs text-archive mb-1">Leave empty if not known.</p>
                    <input
                      id={`${fid}-on`}
                      type="date"
                      value={flag.on}
                      onChange={(e) => onChange(f.value, { ...flag, on: e.target.value })}
                      aria-describedby={`${fid}-on-hint`}
                      className={fieldClass}
                    />
                  </div>
                  <TextField
                    id={`${fid}-reason`}
                    label={f.reasonLabel}
                    value={flag.reason}
                    onChange={(v) => onChange(f.value, { ...flag, reason: v })}
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}

/** A location select listing the library's locations in use, and the
 *  copy's current one even when it is no longer in use. */
function LocationSelect({
  id, label, hint, value, onChange, emptyLabel, current, locations,
}: {
  id: string;
  label: string;
  hint: string;
  value: string;
  onChange: (v: string) => void;
  emptyLabel: string;
  current?: { id: string | null; name: string | null };
  locations: ShelvingLocation[];
}) {
  const showCurrent = current?.id && !locations.some((l) => l.location_id === current.id);
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">{label}</label>
      <p id={`${id}-hint`} className="text-xs text-archive mb-1">{hint}</p>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} aria-describedby={`${id}-hint`} className={fieldClass}>
        <option value="">{emptyLabel}</option>
        {showCurrent && <option value={current.id ?? ''}>{current.name ?? 'Current location'}</option>}
        {locations.map((l) => (
          <option key={l.location_id} value={l.location_id}>{l.code ? `${l.path} (${l.code})` : l.path}</option>
        ))}
      </select>
    </div>
  );
}

function ItemWhereFields({
  id, orgId, holding, draft, current, onChange,
}: {
  id: string;
  orgId: string;
  holding: BibHolding;
  draft: ItemDraft;
  current?: BibItem;
  onChange: (key: 'location_id' | 'temporary_location_id' | 'call_number') => (v: string) => void;
}) {
  const { data: locations } = useQuery({
    queryKey: ['library-locations', orgId],
    queryFn: () => getShelvingLocations(orgId),
  });
  const items = locations?.items ?? [];
  return (
    <fieldset className="sm:col-span-2 border border-lichen rounded-lg p-3">
      <legend className="px-1 text-sm font-medium text-ink">Where it is</legend>
      <p className="text-xs text-archive mb-2">A copy is shelved where its holding is, unless it says otherwise here.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <LocationSelect
          id={`${id}-location`}
          label="Shelved at"
          hint="Only for a copy shelved apart from the rest of its holding."
          value={draft.location_id}
          onChange={onChange('location_id')}
          emptyLabel={`With its holding${holding.location_name ? ` (${holding.location_name})` : ''}`}
          current={current ? { id: current.location_id, name: current.location_name } : undefined}
          locations={items}
        />
        <TextField
          id={`${id}-call`}
          label="Call number"
          hint={holding.call_number
            ? `Leave empty to use the holding's: ${holding.call_number}.`
            : "Leave empty to use the holding's."}
          value={draft.call_number}
          onChange={onChange('call_number')}
        />
        <LocationSelect
          id={`${id}-temporary`}
          label="Temporary location"
          hint="Where the copy is for now: on display, at the bindery, on a reserve shelf. Clear it when the copy is back."
          value={draft.temporary_location_id}
          onChange={onChange('temporary_location_id')}
          emptyLabel="None"
          current={current ? { id: current.temporary_location_id, name: current.temporary_location_name } : undefined}
          locations={items}
        />
      </div>
    </fieldset>
  );
}

/** A select of the library's material or loan types in use, and the
 *  copy's current one even when it is no longer in use. */
function TypeSelect({
  id, label, hint, value, onChange, emptyLabel, current, types,
}: {
  id: string;
  label: string;
  hint: ReactNode;
  value: string;
  onChange: (v: string) => void;
  emptyLabel: string;
  current?: { id: string | null; name: string | null };
  types: LibraryType[];
}) {
  const showCurrent = current?.id && !types.some((t) => t.id === current.id);
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">{label}</label>
      <p id={`${id}-hint`} className="text-xs text-archive mb-1">{hint}</p>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} aria-describedby={`${id}-hint`} className={fieldClass}>
        <option value="">{emptyLabel}</option>
        {showCurrent && <option value={current.id ?? ''}>{current.name ?? 'Current type'}</option>}
        {types.map((t) => (
          <option key={t.id} value={t.id}>{t.code ? `${t.name} (${t.code})` : t.name}</option>
        ))}
      </select>
    </div>
  );
}

function ItemTypeFields({
  id, orgId, draft, current, onChange,
}: {
  id: string;
  orgId: string;
  draft: ItemDraft;
  current?: BibItem;
  onChange: (key: 'material_type_id' | 'loan_type_id' | 'temporary_loan_type_id') => (v: string) => void;
}) {
  const { data: materials } = useQuery({
    queryKey: ['library-types', orgId, 'material-types', 'active'],
    queryFn: () => getLibraryTypes(orgId, 'material-types'),
  });
  const { data: loans } = useQuery({
    queryKey: ['library-types', orgId, 'loan-types', 'active'],
    queryFn: () => getLibraryTypes(orgId, 'loan-types'),
  });
  const typesPage = <Link to={`/organizations/${orgId}/library/types`} className={`text-copper-dark underline rounded ${focusRing}`}>Material and loan types</Link>;
  return (
    <fieldset className="sm:col-span-2 border border-lichen rounded-lg p-3">
      <legend className="px-1 text-sm font-medium text-ink">What it is and how it lends</legend>
      <div className="grid gap-3 sm:grid-cols-2">
        <TypeSelect
          id={`${id}-material`}
          label="Material type"
          hint={<>What this copy is. The library&apos;s list is on {typesPage}.</>}
          value={draft.material_type_id}
          onChange={onChange('material_type_id')}
          emptyLabel="Not set"
          current={current ? { id: current.material_type_id, name: current.material_type_name } : undefined}
          types={materials?.items ?? []}
        />
        <TypeSelect
          id={`${id}-loan`}
          label="Loan type"
          hint="How this copy lends."
          value={draft.loan_type_id}
          onChange={onChange('loan_type_id')}
          emptyLabel="Not set"
          current={current ? { id: current.loan_type_id, name: current.loan_type_name } : undefined}
          types={loans?.items ?? []}
        />
        <TypeSelect
          id={`${id}-temporary-loan`}
          label="Loan type for now"
          hint="How it lends for a while, such as from a reserve shelf. Clear it when that ends."
          value={draft.temporary_loan_type_id}
          onChange={onChange('temporary_loan_type_id')}
          emptyLabel="None"
          current={current ? { id: current.temporary_loan_type_id, name: current.temporary_loan_type_name } : undefined}
          types={loans?.items ?? []}
        />
      </div>
    </fieldset>
  );
}

function ItemForm({
  orgId, holding, current, heading, initial, submitText, onSave, onCancel, cancelLabel, focusOnMount,
}: {
  orgId: string;
  holding: BibHolding;
  /** The copy being edited, if any. */
  current?: BibItem;
  heading: string;
  initial: ItemDraft;
  submitText: string;
  onSave: (input: BibItemInput) => Promise<void>;
  onCancel?: () => void;
  cancelLabel?: string;
  focusOnMount?: boolean;
}) {
  const id = useId();
  const [draft, setDraft] = useState<ItemDraft>(initial);
  const [error, setError] = useState('');
  const firstRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (focusOnMount) firstRef.current?.focus();
  }, [focusOnMount]);

  const set = (key: Exclude<keyof ItemDraft, 'flags'>) => (v: string) => setDraft((d) => ({ ...d, [key]: v }));
  const setFlag = (flag: ItemFlag, next: FlagDraft) => setDraft((d) => ({ ...d, flags: { ...d.flags, [flag]: next } }));
  // A copy in a circulation status keeps it until changed: circulation set it.
  const statuses = ITEM_STATUSES.filter((s) => s.byStaff || s.value === initial.status);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (draft.replacement_cost.trim() && !parseMoney(draft.replacement_cost)) {
      setError('Enter the replacement cost as an amount, such as 35.00, or leave it empty.');
      return;
    }
    try {
      await onSave(itemInput(draft));
      // Adding: ready for the next copy, as copies are often added in a run.
      if (!onCancel) {
        setDraft(emptyItem);
        firstRef.current?.focus();
      }
    } catch (err) {
      setError(`Could not save the item: ${(err as Error).message}`);
      firstRef.current?.focus();
    }
  };

  return (
    <FormShell
      heading={heading}
      headingLevel="h4"
      headingId={`${id}-heading`}
      error={error}
      onSubmit={(e) => void submit(e)}
      onCancel={onCancel}
      cancelLabel={cancelLabel}
      submitText={submitText}
    >
      <TextField
        id={`${id}-barcode`}
        label="Barcode"
        hint="Must be unique in this library. Leave empty if not yet barcoded."
        value={draft.barcode}
        onChange={set('barcode')}
        inputRef={firstRef}
      />
      <TextField id={`${id}-copy`} label="Copy number" value={draft.copy_number} onChange={set('copy_number')} />
      <TextField id={`${id}-enum`} label="Volume or part" hint="Enumeration, for example v. 3." value={draft.enumeration} onChange={set('enumeration')} />
      <TextField id={`${id}-chron`} label="Date or issue" hint="Chronology, for example 1957." value={draft.chronology} onChange={set('chronology')} />
      <div>
        <label htmlFor={`${id}-status`} className="block text-sm font-medium text-ink mb-1">Status</label>
        <p id={`${id}-status-hint`} className="text-xs text-archive mb-1">
          Checked out, in use, paged, awaiting pickup and in transit are set by circulation.
        </p>
        <select
          id={`${id}-status`}
          value={draft.status}
          onChange={(e) => set('status')(e.target.value)}
          aria-describedby={`${id}-status-hint`}
          className={fieldClass}
        >
          {statuses.map((s) => (
            <option key={s.value} value={s.value}>{s.byStaff ? s.label : `${s.label} (set by circulation)`}</option>
          ))}
        </select>
      </div>
      <TextField id={`${id}-condition`} label="Condition note" value={draft.condition_note} onChange={set('condition_note')} multiline />
      <TextField
        id={`${id}-cost`}
        label="Replacement cost (optional)"
        hint="What replacing it would cost: charged if a loan of it is declared lost, when the fine policy charges replacement costs."
        value={draft.replacement_cost}
        onChange={set('replacement_cost')}
      />
      <ItemWhereFields id={id} orgId={orgId} holding={holding} draft={draft} current={current} onChange={set} />
      <ItemTypeFields id={id} orgId={orgId} draft={draft} current={current} onChange={set} />
      <ItemFlagsFields id={id} flags={draft.flags} onChange={setFlag} />
    </FormShell>
  );
}

// ============================================================================
// Items of one holding
// ============================================================================

function ItemStatusCell({ item }: { item: BibItem }) {
  const flags = ITEM_FLAGS.filter((f) => item[f.value]);
  return (
    <>
      {itemStatusLabel(item.status)}
      {item.status_changed_at && (
        <span className="block text-xs text-archive">since {formatDateShort(item.status_changed_at)}</span>
      )}
      {flags.length > 0 && (
        <ul aria-label="Flags" className="flex flex-wrap gap-1 mt-1">
          {flags.map((f) => {
            const on = item[`${f.value}_on`];
            const reason = item[`${f.value}_reason`];
            return (
              <li key={f.value} className="px-2 py-0.5 rounded-full text-xs bg-stone border border-lichen text-ink">
                {[f.label, on ? formatDay(on) : null, reason].filter(Boolean).join(' · ')}
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

/** Where a copy is, when not simply with its holding. */
function ItemWhereCell({ item }: { item: BibItem }) {
  const own = [item.location_id ? item.location_name ?? 'Its own location' : null, item.call_number]
    .filter(Boolean).join(' · ');
  if (!own && !item.temporary_location_id) return <span className="text-archive">With the holding</span>;
  return (
    <>
      {own && <span className="block">{own}</span>}
      {own && item.temporary_location_id && ' '}
      {item.temporary_location_id && (
        <span className="block text-xs text-archive">For now: {item.temporary_location_name ?? 'a temporary location'}</span>
      )}
    </>
  );
}

/** What a copy is and how it lends. */
function ItemTypeCell({ item }: { item: BibItem }) {
  const own = [item.material_type_name, item.loan_type_name].filter(Boolean).join(' · ');
  if (!own && !item.temporary_loan_type_id) return <>—</>;
  return (
    <>
      {own && <span className="block">{own}</span>}
      {own && item.temporary_loan_type_id && ' '}
      {item.temporary_loan_type_id && (
        <span className="block text-xs text-archive">For now: {item.temporary_loan_type_name ?? 'another loan type'}</span>
      )}
    </>
  );
}

function HoldingItems({
  orgId, recordId, holding, label, canEdit, announce, refresh,
}: {
  orgId: string;
  recordId: string;
  holding: BibHolding;
  label: string;
  canEdit: boolean;
  announce: (msg: string) => void;
  refresh: () => Promise<unknown>;
}) {
  const id = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const editRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [editingId, setEditingId] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [mediaForId, setMediaForId] = useState<string | null>(null);
  const mediaRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const items = holding.items;

  // After add or edit, put focus on that row's Edit button once it renders.
  useEffect(() => {
    if (focusId && editRefs.current[focusId]) {
      editRefs.current[focusId]?.focus();
      setFocusId(null);
    }
  }, [focusId, items]);

  const add = async (input: BibItemInput) => {
    const created = await addBibItem(orgId, recordId, holding.holding_id, input);
    await refresh();
    announce(`Added ${created.barcode ? `copy ${created.barcode}` : 'a copy'} to ${label}.`);
  };

  const save = async (item: BibItem, index: number, input: BibItemInput) => {
    await updateBibItem(orgId, recordId, holding.holding_id, item.item_id, input);
    await refresh();
    announce(`Saved ${itemLabel(item, index)}.`);
    setEditingId(null);
    setFocusId(item.item_id);
  };

  const remove = async (item: BibItem, index: number) => {
    setError('');
    try {
      await deleteBibItem(orgId, recordId, holding.holding_id, item.item_id);
      await refresh();
      announce(`Removed ${itemLabel(item, index)} from ${label}.`);
      if (editingId === item.item_id) setEditingId(null);
      headingRef.current?.focus();
    } catch (err) {
      setError(`Could not remove ${itemLabel(item, index)}: ${(err as Error).message}`);
    }
  };

  const editingIndex = items.findIndex((i) => i.item_id === editingId);
  const editing = editingIndex >= 0 ? items[editingIndex] : null;
  const mediaIndex = items.findIndex((i) => i.item_id === mediaForId);
  const mediaFor = mediaIndex >= 0 ? items[mediaIndex] : null;

  const closeMedia = () => {
    const returnTo = mediaForId;
    setMediaForId(null);
    if (returnTo) requestAnimationFrame(() => mediaRefs.current[returnTo]?.focus());
  };

  return (
    <section aria-labelledby={`${id}-heading`} className="mt-6 border border-lichen rounded-lg p-4">
      <h3 id={`${id}-heading`} ref={headingRef} tabIndex={-1} className="text-base font-semibold text-forest mb-2 focus:outline-none">
        Copies in {label}
      </h3>
      {error && (
        <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}
      {items.length === 0 ? (
        <p className="text-sm text-archive">No copies in this holding yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="text-left text-sm text-archive pb-2">
              {items.length === 1 ? '1 copy' : `${items.length} copies`} in {label}
            </caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Barcode</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Copy</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Volume or part</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Date or issue</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Where</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Type</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Status</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Condition</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Media</th>
                {canEdit && <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {items.map((item, index) => (
                <tr key={item.item_id} className="align-top">
                  <th scope="row" className="px-3 py-2 text-left font-medium text-ink">
                    {item.barcode || <span className="text-archive font-normal">No barcode</span>}
                  </th>
                  <td className="px-3 py-2 text-ink">{item.copy_number || '—'}</td>
                  <td className="px-3 py-2 text-ink">{item.enumeration || '—'}</td>
                  <td className="px-3 py-2 text-ink">{item.chronology || '—'}</td>
                  <td className="px-3 py-2 text-ink">
                    <ItemWhereCell item={item} />
                  </td>
                  <td className="px-3 py-2 text-ink">
                    <ItemTypeCell item={item} />
                  </td>
                  <td className="px-3 py-2 text-ink">
                    <ItemStatusCell item={item} />
                  </td>
                  <td className="px-3 py-2 text-ink whitespace-pre-line">{item.condition_note || '—'}</td>
                  <td className="px-3 py-2 text-ink">
                    <button
                      type="button"
                      ref={(el) => { mediaRefs.current[item.item_id] = el; }}
                      onClick={() => setMediaForId(item.item_id)}
                      aria-label={`Media for ${itemLabel(item, index)}: ${item.media_count === 1 ? '1 file' : `${item.media_count} files`}`}
                      className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                    >
                      {item.media_count === 0 ? 'None' : item.media_count === 1 ? '1 file' : `${item.media_count} files`}
                    </button>
                  </td>
                  {canEdit && (
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          ref={(el) => { editRefs.current[item.item_id] = el; }}
                          onClick={() => setEditingId(item.item_id)}
                          aria-label={`Edit ${itemLabel(item, index)}`}
                          className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => void remove(item, index)}
                          aria-label={`Remove ${itemLabel(item, index)} from ${label}`}
                          className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}
                        >
                          Remove
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {canEdit && (editing ? (
        <ItemForm
          key={editing.item_id}
          orgId={orgId}
          holding={holding}
          current={editing}
          heading={`Edit ${itemLabel(editing, editingIndex)}`}
          initial={itemDraft(editing)}
          submitText="Save copy"
          onSave={(input) => save(editing, editingIndex, input)}
          onCancel={() => { setEditingId(null); setFocusId(editing.item_id); }}
          cancelLabel={`Cancel editing ${itemLabel(editing, editingIndex)}`}
          focusOnMount
        />
      ) : (
        <AddArea label={`Add a copy to ${label}`} doneLabel="Done adding copies">
          {() => (
            <ItemForm
              orgId={orgId}
              holding={holding}
              heading={`Add a copy to ${label}`}
              initial={emptyItem}
              submitText="Add copy"
              onSave={add}
            />
          )}
        </AddArea>
      ))}

      <SlideOver
        isOpen={!!mediaFor}
        onClose={closeMedia}
        title={mediaFor ? `Media for ${itemLabel(mediaFor, mediaIndex)}` : 'Copy media'}
        subtitle={label}
        width="xl"
      >
        {mediaFor && (
          <LibraryMedia
            orgId={orgId}
            target={{ kind: 'item', recordId, holdingId: holding.holding_id, itemId: mediaFor.item_id }}
            canEdit={canEdit}
            title={`Photographs of ${itemLabel(mediaFor, mediaIndex)}`}
            onChange={() => void refresh()}
          />
        )}
      </SlideOver>
    </section>
  );
}

// ============================================================================
// Holdings
// ============================================================================

interface Props {
  orgId: string;
  recordId: string;
  holdings: BibHolding[];
  canEdit: boolean;
}

/** Holdings of a library record, each with its items: tables plus add/edit/remove.
 * Shown inside a workspace section, which gives it its heading. */
export function LibraryHoldings({ orgId, recordId, holdings, canEdit }: Props) {
  const queryClient = useQueryClient();
  const topRef = useRef<HTMLDivElement>(null);
  const editRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [announcement, setAnnouncement] = useState('');
  const [error, setError] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<{ holding: BibHolding; label: string } | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['library-record', orgId, recordId] });

  useEffect(() => {
    if (focusId && editRefs.current[focusId]) {
      editRefs.current[focusId]?.focus();
      setFocusId(null);
    }
  }, [focusId, holdings]);

  const add = async (input: BibHoldingInput) => {
    const created = await addBibHolding(orgId, recordId, input);
    await refresh();
    setAnnouncement(`Added holding ${holdings.length + 1}. You can now add its copies.`);
    setFocusId(created.holding_id);
  };

  const save = async (h: BibHolding, label: string, input: BibHoldingInput) => {
    await updateBibHolding(orgId, recordId, h.holding_id, input);
    await refresh();
    setAnnouncement(`Saved ${label}.`);
    setEditingId(null);
    setFocusId(h.holding_id);
  };

  const remove = async (h: BibHolding, label: string) => {
    setError('');
    try {
      await deleteBibHolding(orgId, recordId, h.holding_id);
      await refresh();
      const n = h.items.length;
      setAnnouncement(`Removed ${label}${n ? ` and its ${n === 1 ? 'copy' : `${n} copies`}` : ''}.`);
      if (editingId === h.holding_id) setEditingId(null);
      topRef.current?.focus();
    } catch (err) {
      setError(`Could not remove ${label}: ${(err as Error).message}`);
    }
  };

  const editingIndex = holdings.findIndex((h) => h.holding_id === editingId);
  const editing = editingIndex >= 0 ? holdings[editingIndex] : null;

  return (
    <div ref={topRef} tabIndex={-1} role="group" aria-label="Holdings and copies" className="focus:outline-none">
      <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
      {error && (
        <p role="alert" className="mb-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">
          {error}
        </p>
      )}

      {holdings.length === 0 ? (
        <p className="text-sm text-archive">No holdings yet. Add a holding for each location where the library keeps this title, then add its copies.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="text-left text-sm text-archive pb-2">
              {holdings.length === 1 ? '1 holding' : `${holdings.length} holdings`}
            </caption>
            <thead className="bg-stone/50">
              <tr>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Holding</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Holdings statement</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Public note</th>
                <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Copies</th>
                {canEdit && <th scope="col" className="px-3 py-2 text-left font-medium text-ink">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-lichen">
              {holdings.map((h, index) => {
                const label = holdingLabel(h, index);
                return (
                  <tr key={h.holding_id} className="align-top">
                    <th scope="row" className="px-3 py-2 text-left font-medium text-ink">
                      {label}
                      {h.suppressed && <div className="text-xs font-normal text-archive">Hidden from the public catalog</div>}
                    </th>
                    <td className="px-3 py-2 text-ink">{h.holdings_statement || '—'}</td>
                    <td className="px-3 py-2 text-ink whitespace-pre-line">{h.public_note || '—'}</td>
                    <td className="px-3 py-2 text-ink">{h.items.length}</td>
                    {canEdit && (
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            ref={(el) => { editRefs.current[h.holding_id] = el; }}
                            onClick={() => setEditingId(h.holding_id)}
                            aria-label={`Edit ${label}`}
                            className={`btn btn-tertiary min-h-[44px] ${focusRing}`}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            onClick={() => (h.items.length ? setConfirmRemove({ holding: h, label }) : void remove(h, label))}
                            aria-label={`Remove ${label}`}
                            className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}
                          >
                            Remove
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {canEdit && (editing ? (
        <HoldingForm
          key={editing.holding_id}
          orgId={orgId}
          heading={`Edit ${holdingLabel(editing, editingIndex)}`}
          initial={holdingDraft(editing)}
          submitText="Save holding"
          onSave={(input) => save(editing, holdingLabel(editing, editingIndex), input)}
          onCancel={() => { setEditingId(null); setFocusId(editing.holding_id); }}
          cancelLabel={`Cancel editing ${holdingLabel(editing, editingIndex)}`}
          currentLocation={editing.location_id ? { id: editing.location_id, name: editing.location_name } : undefined}
          focusOnMount
        />
      ) : (
        <AddArea label="Add a holding">
          {({ close }) => (
            <HoldingForm
              orgId={orgId}
              heading="Add a holding"
              initial={emptyHolding}
              submitText="Add holding"
              onSave={async (input) => { await add(input); close(false); }}
              onCancel={() => close()}
              cancelLabel="Cancel adding a holding"
            />
          )}
        </AddArea>
      ))}

      {holdings.map((h, index) => (
        <HoldingItems
          key={h.holding_id}
          orgId={orgId}
          recordId={recordId}
          holding={h}
          label={holdingLabel(h, index)}
          canEdit={canEdit}
          announce={setAnnouncement}
          refresh={refresh}
        />
      ))}

      <ConfirmDialog
        isOpen={!!confirmRemove}
        onClose={() => setConfirmRemove(null)}
        onConfirm={() => { if (confirmRemove) void remove(confirmRemove.holding, confirmRemove.label); }}
        title={confirmRemove ? `Remove ${confirmRemove.label}?` : 'Remove holding?'}
        message={confirmRemove
          ? `This also removes its ${confirmRemove.holding.items.length === 1 ? 'copy' : `${confirmRemove.holding.items.length} copies`}. Linked object records are not changed.`
          : ''}
        confirmText="Remove holding"
        confirmStyle="danger"
      />
    </div>
  );
}
