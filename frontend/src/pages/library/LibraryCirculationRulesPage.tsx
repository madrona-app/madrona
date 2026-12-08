/**
 * LibraryCirculationRulesPage — how the library lends.
 *
 * Route: /organizations/:orgId/library/circulation-rules
 *
 * Loan policies say how a copy may be lent (for how long, how often renewed,
 * how many at once) or that copies under it are for use in the library only.
 * Circulation rules choose a policy by shelving location (covering the
 * locations below it), patron category, loan type and material type; the
 * rule naming the most wins, and with no rule nothing is lent. A tester says
 * which rule applies to a copy for a patron. A loan policy may name a fine
 * policy: what loans under it are fined while overdue, and charged when
 * declared lost. Seeing all this takes
 * library.circulation.view; changing it library.circulation.manage.
 * Backend: routers/library_circulation.py.
 */
import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Scale } from 'lucide-react';
import {
  createCirculationRule,
  createFinePolicy,
  createLoanPolicy,
  deleteCirculationRule,
  deleteFinePolicy,
  deleteLoanPolicy,
  getCirculationRules,
  getFinePolicies,
  getLibraryTypes,
  getLoanPolicies,
  getShelvingLocations,
  matchCirculationRule,
  updateCirculationRule,
  updateFinePolicy,
  updateLoanPolicy,
  libraryFinePoliciesQueryKey,
  type FineUnit,
  type LibraryCirculationMatch,
  type LibraryCirculationRule,
  type ClosedDayDue,
  type LibraryFinePolicy,
  type LibraryLoanPolicy,
  type LoanPeriodUnit,
} from '../../lib/api/library';
import { formatDateShort, formatTime } from '@/lib/formatters';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import TimeZoneNotice from '../../components/library/TimeZoneNotice';
import ConfirmDialog from '../../components/ConfirmDialog';
import {
  CLOSED_DAY_OPTIONS, hasFallback, lendsFor, policyTerms, ruleLabel, UNIT_OPTIONS,
} from '../../components/library/circulationText';
import { finePolicySummary, lostPolicySummary, parseMoney } from '../../components/library/fineText';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const th = 'px-4 py-3 text-left text-sm font-medium text-ink';
const td = 'px-4 py-3 text-ink align-top';

function Section({ title, intro, action, children }: { title: string; intro?: ReactNode; action?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <h2 id={id} className="text-lg font-medium text-ink">{title}</h2>
        {action}
      </div>
      {intro && <div className="text-sm text-archive mb-4 space-y-2">{intro}</div>}
      {children}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Policies
// ---------------------------------------------------------------------------

interface PolicyDraft {
  name: string;
  description: string;
  loanable: boolean;
  loan_period: string;
  loan_period_unit: LoanPeriodUnit;
  max_renewals: string;
  max_loans: string;
  closed_day_due: ClosedDayDue;
  holds_allowed: boolean;
  fine_policy_id: string;
}

const toPolicyDraft = (p: LibraryLoanPolicy | null): PolicyDraft => ({
  name: p?.name ?? '',
  description: p?.description ?? '',
  loanable: p?.loanable ?? true,
  loan_period: p?.loan_period != null ? String(p.loan_period) : '3',
  loan_period_unit: p?.loan_period_unit ?? 'weeks',
  max_renewals: String(p?.max_renewals ?? 0),
  max_loans: p?.max_loans != null ? String(p.max_loans) : '',
  closed_day_due: p?.closed_day_due ?? 'next_open_day',
  holds_allowed: p?.holds_allowed ?? true,
  fine_policy_id: p?.fine_policy?.id ?? '',
});

function PolicyForm({ policy, finePolicies, onSave, onCancel }: {
  policy: LibraryLoanPolicy | null;
  finePolicies: { id: string; name: string }[];
  onSave: (draft: PolicyDraft) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(() => toPolicyDraft(policy));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = <K extends keyof PolicyDraft>(key: K) => (value: PolicyDraft[K]) => setDraft((d) => ({ ...d, [key]: value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.name.trim()) return setError('Give the policy a name.');
    if (draft.loanable) {
      const period = Number(draft.loan_period);
      if (!Number.isInteger(period) || period < 1 || period > 1000) return setError('A loan lasts a whole number from 1 to 1000.');
      const renewals = Number(draft.max_renewals);
      if (!Number.isInteger(renewals) || renewals < 0 || renewals > 100) return setError('Renewals are a whole number from 0 to 100.');
      if (draft.max_loans && (!Number.isInteger(Number(draft.max_loans)) || Number(draft.max_loans) < 1)) {
        return setError('The limit is a whole number of copies, or empty for no limit.');
      }
    }
    setSaving(true);
    try {
      await onSave(draft);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label={policy ? `Change ${policy.name}` : 'Add a loan policy'} className="border border-lichen rounded-lg p-4 mb-4 space-y-4">
      {error && <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name</label>
          <input id={`${id}-name`} value={draft.name} maxLength={200} onChange={(e) => set('name')(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${id}-description`} className="block text-sm font-medium text-ink mb-1">Description (optional)</label>
          <input id={`${id}-description`} value={draft.description} maxLength={2000} onChange={(e) => set('description')(e.target.value)} className={fieldClass} />
        </div>
      </div>
      <div className="flex items-start gap-2">
        <input id={`${id}-loanable`} type="checkbox" checked={draft.loanable} onChange={(e) => set('loanable')(e.target.checked)} className="mt-1" />
        <label htmlFor={`${id}-loanable`} className="text-sm text-ink">
          Copies can be borrowed
          <span className="block text-xs text-archive">Unticked: copies are for use in the library only, requested and used in the reading room.</span>
        </label>
      </div>
      {draft.loanable && (
        <div className="grid gap-4 sm:grid-cols-4">
          <div>
            <label htmlFor={`${id}-period`} className="block text-sm font-medium text-ink mb-1">Lends for</label>
            <input id={`${id}-period`} type="number" min={1} max={1000} value={draft.loan_period} onChange={(e) => set('loan_period')(e.target.value)} className={fieldClass} />
          </div>
          <div>
            <label htmlFor={`${id}-unit`} className="block text-sm font-medium text-ink mb-1">Unit</label>
            <select id={`${id}-unit`} value={draft.loan_period_unit} onChange={(e) => set('loan_period_unit')(e.target.value as LoanPeriodUnit)} className={fieldClass}>
              {UNIT_OPTIONS.map((u) => <option key={u.value} value={u.value}>{u.many}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor={`${id}-renewals`} className="block text-sm font-medium text-ink mb-1">Renewals</label>
            <input id={`${id}-renewals`} type="number" min={0} max={100} value={draft.max_renewals} onChange={(e) => set('max_renewals')(e.target.value)} className={fieldClass} />
          </div>
          <div>
            <label htmlFor={`${id}-limit`} className="block text-sm font-medium text-ink mb-1">At most at once</label>
            <input id={`${id}-limit`} type="number" min={1} value={draft.max_loans} onChange={(e) => set('max_loans')(e.target.value)} aria-describedby={`${id}-limit-hint`} className={fieldClass} />
            <p id={`${id}-limit-hint`} className="text-xs text-archive mt-1">Per patron. Empty: no limit.</p>
          </div>
          <div className="sm:col-span-4">
            <label htmlFor={`${id}-closed`} className="block text-sm font-medium text-ink mb-1">If due on a day the library is closed</label>
            <select id={`${id}-closed`} value={draft.closed_day_due} onChange={(e) => set('closed_day_due')(e.target.value as ClosedDayDue)} aria-describedby={`${id}-closed-hint`} className={`${fieldClass} sm:max-w-md`}>
              {CLOSED_DAY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
            <p id={`${id}-closed-hint`} className="text-xs text-archive mt-1">The days it is closed are on the Calendar page.</p>
          </div>
          <div className="sm:col-span-4 flex items-start gap-2">
            <input id={`${id}-holds`} type="checkbox" checked={draft.holds_allowed} onChange={(e) => set('holds_allowed')(e.target.checked)} aria-describedby={`${id}-holds-hint`} className="mt-1" />
            <div>
              <label htmlFor={`${id}-holds`} className="text-sm font-medium text-ink">Patrons may place holds</label>
              <p id={`${id}-holds-hint`} className="text-xs text-archive">On copies lent under this policy, to borrow the next one back.</p>
            </div>
          </div>
          <div className="sm:col-span-4">
            <label htmlFor={`${id}-fines`} className="block text-sm font-medium text-ink mb-1">Fines and fees</label>
            <select id={`${id}-fines`} value={draft.fine_policy_id} onChange={(e) => set('fine_policy_id')(e.target.value)} aria-describedby={`${id}-fines-hint`} className={`${fieldClass} sm:max-w-md`}>
              <option value="">None: loans under it are never charged</option>
              {finePolicies.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
            <p id={`${id}-fines-hint`} className="text-xs text-archive mt-1">Fine policies are listed below this one.</p>
          </div>
        </div>
      )}
      <p className="text-xs text-archive">
        Loans by the day, week or month are due at 23:59 on their last day; loans by the hour, that many hours later.
      </p>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>{saving ? 'Saving…' : 'Save policy'}</button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

const policyInput = (d: PolicyDraft) => ({
  name: d.name.trim(),
  description: d.description.trim() || null,
  loanable: d.loanable,
  ...(d.loanable
    ? {
      loan_period: Number(d.loan_period),
      loan_period_unit: d.loan_period_unit,
      max_renewals: Number(d.max_renewals),
      max_loans: d.max_loans ? Number(d.max_loans) : null,
      closed_day_due: d.closed_day_due,
      holds_allowed: d.holds_allowed,
      fine_policy_id: d.fine_policy_id || null,
    }
    : { loan_period: null, loan_period_unit: null, max_renewals: 0, max_loans: null, fine_policy_id: null }),
});

// ---------------------------------------------------------------------------
// Fine policies
// ---------------------------------------------------------------------------

interface FineDraft {
  name: string;
  description: string;
  overdue_fine: string;
  overdue_fine_unit: FineUnit;
  grace_period: string;
  max_overdue_fine: string;
  count_closed_days: boolean;
  charge_replacement_cost: boolean;
  lost_item_fee: string;
  lost_processing_fee: string;
  refund_lost_fee: boolean;
  refund_processing_fee: boolean;
  lost_refund_days: string;
  lost_after_days: string;
}

const toFineDraft = (f: LibraryFinePolicy | null): FineDraft => ({
  name: f?.name ?? '',
  description: f?.description ?? '',
  overdue_fine: f?.overdue_fine ?? '',
  overdue_fine_unit: f?.overdue_fine_unit ?? 'day',
  grace_period: String(f?.grace_period ?? 0),
  max_overdue_fine: f?.max_overdue_fine ?? '',
  count_closed_days: f?.count_closed_days ?? false,
  charge_replacement_cost: f?.charge_replacement_cost ?? true,
  lost_item_fee: f?.lost_item_fee ?? '',
  lost_processing_fee: f?.lost_processing_fee ?? '',
  refund_lost_fee: f?.refund_lost_fee ?? true,
  refund_processing_fee: f?.refund_processing_fee ?? false,
  lost_refund_days: f?.lost_refund_days != null ? String(f.lost_refund_days) : '',
  lost_after_days: f?.lost_after_days != null ? String(f.lost_after_days) : '',
});

/** Money typed in a field that may be left empty: the text to send, null
 * when empty, or undefined when it isn't money. */
const optionalMoney = (text: string): string | null | undefined => (text.trim() ? parseMoney(text) ?? undefined : null);

function FinePolicyForm({ policy, currency, onSave, onCancel }: {
  policy: LibraryFinePolicy | null;
  currency: string;
  onSave: (input: ReturnType<typeof fineInput>) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(() => toFineDraft(policy));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = <K extends keyof FineDraft>(key: K) => (value: FineDraft[K]) => setDraft((d) => ({ ...d, [key]: value }));
  const unit = draft.overdue_fine_unit === 'hour' ? 'hours' : 'days';

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.name.trim()) return setError('Give the policy a name.');
    const fine = optionalMoney(draft.overdue_fine);
    if (fine === undefined) return setError(`Enter the fine as an amount in ${currency}, such as 0.25, or leave it empty for none.`);
    const grace = Number(draft.grace_period || '0');
    if (!Number.isInteger(grace) || grace < 0 || grace > 1000) return setError(`The grace period is a whole number of ${unit}, 0 to 1000.`);
    const max = optionalMoney(draft.max_overdue_fine);
    if (max === undefined) return setError('Enter the most a loan is fined as an amount, or leave it empty for no limit.');
    const lostFee = optionalMoney(draft.lost_item_fee);
    if (lostFee === undefined) return setError(`Enter the charge for a lost copy as an amount in ${currency}, or leave it empty.`);
    const processing = optionalMoney(draft.lost_processing_fee);
    if (processing === undefined) return setError(`Enter the processing fee as an amount in ${currency}, or leave it empty for none.`);
    const days = draft.lost_refund_days.trim() ? Number(draft.lost_refund_days) : null;
    if (days !== null && (!Number.isInteger(days) || days < 1 || days > 3650)) {
      return setError('Refund within a whole number of days, 1 to 3650, or leave it empty for whenever it comes back.');
    }
    const after = draft.lost_after_days.trim() ? Number(draft.lost_after_days) : null;
    if (after !== null && (!Number.isInteger(after) || after < 1 || after > 3650)) {
      return setError('Count loans as lost after a whole number of days, 1 to 3650, or leave it empty.');
    }
    if (!fine && !draft.charge_replacement_cost && !lostFee && !processing && after === null) {
      return setError(
        'This policy would do nothing: give a fine for being late, say what a lost copy is charged, or when loans are counted as lost.',
      );
    }
    setSaving(true);
    try {
      await onSave(fineInput(draft, { fine, grace, max, lostFee, processing, days, after }));
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label={policy ? `Change ${policy.name}` : 'Add a fine policy'} className="border border-lichen rounded-lg p-4 mb-4 space-y-4">
      {error && <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink mb-1">Name</label>
          <input id={`${id}-name`} value={draft.name} maxLength={200} onChange={(e) => set('name')(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${id}-description`} className="block text-sm font-medium text-ink mb-1">Description (optional)</label>
          <input id={`${id}-description`} value={draft.description} maxLength={2000} onChange={(e) => set('description')(e.target.value)} className={fieldClass} />
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-4">
        <div>
          <label htmlFor={`${id}-fine`} className="block text-sm font-medium text-ink mb-1">Fine ({currency})</label>
          <input id={`${id}-fine`} inputMode="decimal" value={draft.overdue_fine} onChange={(e) => set('overdue_fine')(e.target.value)} aria-describedby={`${id}-fine-hint`} className={fieldClass} />
          <p id={`${id}-fine-hint`} className="text-xs text-archive mt-1">Empty: never fined for being late.</p>
        </div>
        <div>
          <label htmlFor={`${id}-unit`} className="block text-sm font-medium text-ink mb-1">For each</label>
          <select id={`${id}-unit`} value={draft.overdue_fine_unit} onChange={(e) => set('overdue_fine_unit')(e.target.value as FineUnit)} className={fieldClass}>
            <option value="day">Day overdue</option>
            <option value="hour">Hour overdue</option>
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-grace`} className="block text-sm font-medium text-ink mb-1">Grace ({unit})</label>
          <input id={`${id}-grace`} type="number" min={0} max={1000} value={draft.grace_period} onChange={(e) => set('grace_period')(e.target.value)} aria-describedby={`${id}-grace-hint`} className={fieldClass} />
          <p id={`${id}-grace-hint`} className="text-xs text-archive mt-1">Back within it: no fine. Later: fined for all of it.</p>
        </div>
        <div>
          <label htmlFor={`${id}-max`} className="block text-sm font-medium text-ink mb-1">At most a loan ({currency})</label>
          <input id={`${id}-max`} inputMode="decimal" value={draft.max_overdue_fine} onChange={(e) => set('max_overdue_fine')(e.target.value)} aria-describedby={`${id}-max-hint`} className={fieldClass} />
          <p id={`${id}-max-hint`} className="text-xs text-archive mt-1">Empty: no limit.</p>
        </div>
      </div>
      <div className="flex items-start gap-2">
        <input id={`${id}-closed`} type="checkbox" checked={draft.count_closed_days} onChange={(e) => set('count_closed_days')(e.target.checked)} className="mt-1" />
        <label htmlFor={`${id}-closed`} className="text-sm text-ink">
          Count days the library is closed
          <span className="block text-xs text-archive">Unticked: closed days, and their hours, are not fined.</span>
        </label>
      </div>
      <p className="text-xs text-archive">
        A fine is charged when a late copy is checked in or its loan renewed. Changing a policy changes only fines charged after.
      </p>
      <fieldset className="border-t border-lichen pt-4 space-y-4">
        <legend className="text-sm font-medium text-ink pr-2">Lost copies</legend>
        <div className="sm:w-1/3">
          <label htmlFor={`${id}-lost-after`} className="block text-sm font-medium text-ink mb-1">Count as lost after (days)</label>
          <input id={`${id}-lost-after`} type="number" min={1} max={3650} value={draft.lost_after_days} onChange={(e) => set('lost_after_days')(e.target.value)} aria-describedby={`${id}-lost-after-hint`} className={fieldClass} />
          <p id={`${id}-lost-after-hint`} className="text-xs text-archive mt-1">
            Still out this many days after its due day: declared lost automatically and charged as below. Empty: only
            when staff declare it lost.
          </p>
        </div>
        <div className="flex items-start gap-2">
          <input id={`${id}-replacement`} type="checkbox" checked={draft.charge_replacement_cost} onChange={(e) => set('charge_replacement_cost')(e.target.checked)} className="mt-1" />
          <label htmlFor={`${id}-replacement`} className="text-sm text-ink">
            Charge a copy&apos;s replacement cost, when it has one
            <span className="block text-xs text-archive">Set on the copy, on its record.</span>
          </label>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <label htmlFor={`${id}-lost-fee`} className="block text-sm font-medium text-ink mb-1">
              {draft.charge_replacement_cost ? `Charge for a copy without one (${currency})` : `Charge for a lost copy (${currency})`}
            </label>
            <input id={`${id}-lost-fee`} inputMode="decimal" value={draft.lost_item_fee} onChange={(e) => set('lost_item_fee')(e.target.value)} aria-describedby={`${id}-lost-fee-hint`} className={fieldClass} />
            <p id={`${id}-lost-fee-hint`} className="text-xs text-archive mt-1">Empty: nothing.</p>
          </div>
          <div>
            <label htmlFor={`${id}-processing`} className="block text-sm font-medium text-ink mb-1">Processing fee ({currency})</label>
            <input id={`${id}-processing`} inputMode="decimal" value={draft.lost_processing_fee} onChange={(e) => set('lost_processing_fee')(e.target.value)} aria-describedby={`${id}-processing-hint`} className={fieldClass} />
            <p id={`${id}-processing-hint`} className="text-xs text-archive mt-1">For replacing it. Empty: none.</p>
          </div>
          <div>
            <label htmlFor={`${id}-refund-days`} className="block text-sm font-medium text-ink mb-1">Refund if back within (days)</label>
            <input id={`${id}-refund-days`} type="number" min={1} max={3650} value={draft.lost_refund_days} onChange={(e) => set('lost_refund_days')(e.target.value)} aria-describedby={`${id}-refund-days-hint`} className={fieldClass} />
            <p id={`${id}-refund-days-hint`} className="text-xs text-archive mt-1">Of being declared lost. Empty: whenever it comes back.</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <div className="flex items-start gap-2">
            <input id={`${id}-refund-lost`} type="checkbox" checked={draft.refund_lost_fee} onChange={(e) => set('refund_lost_fee')(e.target.checked)} className="mt-1" />
            <label htmlFor={`${id}-refund-lost`} className="text-sm text-ink">Refund the charge for the copy if it comes back</label>
          </div>
          <div className="flex items-start gap-2">
            <input id={`${id}-refund-processing`} type="checkbox" checked={draft.refund_processing_fee} onChange={(e) => set('refund_processing_fee')(e.target.checked)} className="mt-1" />
            <label htmlFor={`${id}-refund-processing`} className="text-sm text-ink">Refund the processing fee too</label>
          </div>
        </div>
        <p className="text-xs text-archive">
          Charged when a loan is declared lost, as the policy is then. When the copy comes back, what is refunded is no
          longer owed, and what was paid on it is owed back to the patron. Overdue fines stand.
        </p>
      </fieldset>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>{saving ? 'Saving…' : 'Save fine policy'}</button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

function fineInput(d: FineDraft, v: {
  fine: string | null; grace: number; max: string | null; lostFee: string | null; processing: string | null;
  days: number | null; after: number | null;
}) {
  return {
    name: d.name.trim(),
    description: d.description.trim() || null,
    overdue_fine: v.fine,
    overdue_fine_unit: d.overdue_fine_unit,
    grace_period: v.grace,
    max_overdue_fine: v.max,
    count_closed_days: d.count_closed_days,
    charge_replacement_cost: d.charge_replacement_cost,
    lost_item_fee: v.lostFee,
    lost_processing_fee: v.processing,
    refund_lost_fee: d.refund_lost_fee,
    refund_processing_fee: d.refund_processing_fee,
    lost_refund_days: v.days,
    lost_after_days: v.after,
  };
}

// ---------------------------------------------------------------------------
// Rules
// ---------------------------------------------------------------------------

interface Choice { id: string; name: string }
interface Choices {
  locations: Choice[];
  categories: Choice[];
  loanTypes: Choice[];
  materialTypes: Choice[];
  policies: Choice[];
}

const MATCHERS = [
  { key: 'location_id', label: 'Shelving location', field: 'location', list: 'locations', hint: 'Covers copies there and in the locations below it.' },
  { key: 'patron_category_id', label: 'Patron category', field: 'patron_category', list: 'categories', hint: null },
  { key: 'loan_type_id', label: 'Loan type', field: 'loan_type', list: 'loanTypes', hint: 'A copy’s loan type for now, else its own.' },
  { key: 'material_type_id', label: 'Material type', field: 'material_type', list: 'materialTypes', hint: null },
] as const;

type RuleDraft = Record<(typeof MATCHERS)[number]['key'] | 'loan_policy_id' | 'notes', string>;

const toRuleDraft = (r: LibraryCirculationRule | null): RuleDraft => ({
  location_id: r?.location?.id ?? '',
  patron_category_id: r?.patron_category?.id ?? '',
  loan_type_id: r?.loan_type?.id ?? '',
  material_type_id: r?.material_type?.id ?? '',
  loan_policy_id: r?.loan_policy.id ?? '',
  notes: r?.notes ?? '',
});

function RuleForm({ rule, choices, onSave, onCancel }: {
  rule: LibraryCirculationRule | null;
  choices: Choices;
  onSave: (draft: RuleDraft) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(() => toRuleDraft(rule));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = (key: keyof RuleDraft) => (value: string) => setDraft((d) => ({ ...d, [key]: value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!draft.loan_policy_id) return setError('Choose the loan policy the rule applies.');
    setSaving(true);
    try {
      await onSave(draft);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label={rule ? 'Change rule' : 'Add a rule'} className="border border-lichen rounded-lg p-4 mb-4 space-y-4">
      {error && <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        {MATCHERS.map((m) => (
          <div key={m.key}>
            <label htmlFor={`${id}-${m.key}`} className="block text-sm font-medium text-ink mb-1">{m.label}</label>
            <select
              id={`${id}-${m.key}`}
              value={draft[m.key]}
              onChange={(e) => set(m.key)(e.target.value)}
              aria-describedby={m.hint ? `${id}-${m.key}-hint` : undefined}
              className={fieldClass}
            >
              <option value="">Any</option>
              {choices[m.list].map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            {m.hint && <p id={`${id}-${m.key}-hint`} className="text-xs text-archive mt-1">{m.hint}</p>}
          </div>
        ))}
        <div>
          <label htmlFor={`${id}-policy`} className="block text-sm font-medium text-ink mb-1">Loan policy</label>
          <select id={`${id}-policy`} value={draft.loan_policy_id} onChange={(e) => set('loan_policy_id')(e.target.value)} className={fieldClass}>
            <option value="">Choose a policy</option>
            {choices.policies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-notes`} className="block text-sm font-medium text-ink mb-1">Notes (optional)</label>
          <input id={`${id}-notes`} value={draft.notes} maxLength={2000} onChange={(e) => set('notes')(e.target.value)} className={fieldClass} />
        </div>
      </div>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={saving} className={`btn btn-primary min-h-[44px] ${focusRing}`}>{saving ? 'Saving…' : 'Save rule'}</button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

const ruleInput = (d: RuleDraft) => Object.fromEntries(
  Object.entries(d).map(([k, v]) => [k, v.trim() || null]),
);

// ---------------------------------------------------------------------------
// Which rule applies
// ---------------------------------------------------------------------------

function Tester({ orgId }: { orgId: string }) {
  const id = useId();
  const [barcode, setBarcode] = useState('');
  const [card, setCard] = useState('');
  const [result, setResult] = useState<LibraryCirculationMatch | null>(null);
  const [error, setError] = useState('');

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setResult(null);
    if (!barcode.trim()) return setError('Enter the copy’s barcode.');
    try {
      setResult(await matchCirculationRule(orgId, { barcode: barcode.trim(), ...(card.trim() ? { card_number: card.trim() } : {}) }));
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <>
      <form onSubmit={(e) => void submit(e)} noValidate aria-label="Which rule applies" className="flex flex-wrap items-end gap-3 mb-4">
        <div>
          <label htmlFor={`${id}-barcode`} className="block text-sm font-medium text-ink mb-1">Barcode</label>
          <input id={`${id}-barcode`} value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off" className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`${id}-card`} className="block text-sm font-medium text-ink mb-1">Card number (optional)</label>
          <input id={`${id}-card`} value={card} onChange={(e) => setCard(e.target.value)} autoComplete="off" className={fieldClass} />
        </div>
        <button type="submit" className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Check</button>
      </form>
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div role="status" aria-live="polite">
        {result && (
          <div className="border border-lichen rounded-lg p-4 space-y-2 text-sm">
            <p className="font-medium text-ink">
              {result.title}{result.barcode ? ` (${result.barcode})` : ''}{result.patron_name ? `, for ${result.patron_name}` : ', for a patron in no category'}
            </p>
            <p className="text-archive">
              {[result.location?.name, result.loan_type?.name, result.material_type?.name, result.patron_category?.name]
                .filter(Boolean).join(' · ') || 'No location, types or category'}
            </p>
            {result.loanable && result.loan_policy ? (
              <p className="text-ink">
                Lent under <strong>{result.loan_policy.name}</strong> for {lendsFor(result.loan_policy).toLowerCase()}
                {result.due_at && `: a loan made now is due ${formatDateShort(result.due_at)} at ${formatTime(result.due_at)}`}.
              </p>
            ) : (
              <p className="text-ink">Not lent. {result.reason}</p>
            )}
            {result.rule && <p className="text-archive">By the rule for {ruleLabel(result.rule)}.</p>}
            {result.also_matched.length > 1 && (
              <p className="text-archive">
                Also matched, weaker: {result.also_matched.slice(1).map((r) => `${ruleLabel(r)} (${r.loan_policy.name})`).join('; ')}.
              </p>
            )}
          </div>
        )}
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// The page
// ---------------------------------------------------------------------------

export default function LibraryCirculationRulesPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const canManage = hasPermission('library.circulation.manage');
  const queryClient = useQueryClient();
  const [editingPolicy, setEditingPolicy] = useState<LibraryLoanPolicy | 'new' | null>(null);
  const [editingFine, setEditingFine] = useState<LibraryFinePolicy | 'new' | null>(null);
  const [editingRule, setEditingRule] = useState<LibraryCirculationRule | 'new' | null>(null);
  const [deleting, setDeleting] = useState<
    | { kind: 'policy'; item: LibraryLoanPolicy }
    | { kind: 'fine'; item: LibraryFinePolicy }
    | { kind: 'rule'; item: LibraryCirculationRule }
    | null
  >(null);
  const [said, setSaid] = useState('');
  const [failure, setFailure] = useState('');

  const policies = useQuery({ queryKey: ['library-loan-policies', orgId], queryFn: () => getLoanPolicies(orgId), enabled: !!orgId });
  const rules = useQuery({ queryKey: ['library-circulation-rules', orgId], queryFn: () => getCirculationRules(orgId), enabled: !!orgId });
  const fines = useQuery({ queryKey: libraryFinePoliciesQueryKey(orgId), queryFn: () => getFinePolicies(orgId), enabled: !!orgId });
  const choices = useQuery({
    queryKey: ['library-circulation-choices', orgId],
    queryFn: async () => {
      const [locations, categories, loanTypes, materialTypes] = await Promise.all([
        getShelvingLocations(orgId),
        getLibraryTypes(orgId, 'patron-categories'),
        getLibraryTypes(orgId, 'loan-types'),
        getLibraryTypes(orgId, 'material-types'),
      ]);
      return {
        locations: locations.items.map((l) => ({ id: l.location_id, name: l.path })),
        categories: categories.items.map((c) => ({ id: c.id, name: c.name })),
        loanTypes: loanTypes.items.map((c) => ({ id: c.id, name: c.name })),
        materialTypes: materialTypes.items.map((c) => ({ id: c.id, name: c.name })),
      };
    },
    enabled: !!orgId && canManage,
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['library-loan-policies', orgId] });
    void queryClient.invalidateQueries({ queryKey: ['library-circulation-rules', orgId] });
    void queryClient.invalidateQueries({ queryKey: libraryFinePoliciesQueryKey(orgId) });
  };

  const savePolicy = async (draft: PolicyDraft) => {
    const existing = editingPolicy === 'new' || editingPolicy === null ? null : editingPolicy;
    const saved = existing ? await updateLoanPolicy(orgId, existing.loan_policy_id, policyInput(draft)) : await createLoanPolicy(orgId, policyInput(draft));
    setEditingPolicy(null);
    setSaid(`Saved the policy ${saved.name}.`);
    refresh();
  };
  const saveFine = async (input: ReturnType<typeof fineInput>) => {
    const existing = editingFine === 'new' || editingFine === null ? null : editingFine;
    const saved = existing ? await updateFinePolicy(orgId, existing.fine_policy_id, input) : await createFinePolicy(orgId, input);
    setEditingFine(null);
    setSaid(`Saved the fine policy ${saved.name}.`);
    refresh();
  };
  const saveRule = async (draft: RuleDraft) => {
    const existing = editingRule === 'new' || editingRule === null ? null : editingRule;
    const saved = existing ? await updateCirculationRule(orgId, existing.rule_id, ruleInput(draft)) : await createCirculationRule(orgId, ruleInput(draft));
    setEditingRule(null);
    setSaid(`Saved the rule for ${ruleLabel(saved).toLowerCase()}.`);
    refresh();
  };
  const remove = async () => {
    const target = deleting;
    setDeleting(null);
    if (!target) return;
    setFailure('');
    try {
      if (target.kind === 'policy') await deleteLoanPolicy(orgId, target.item.loan_policy_id);
      else if (target.kind === 'fine') await deleteFinePolicy(orgId, target.item.fine_policy_id);
      else await deleteCirculationRule(orgId, target.item.rule_id);
      setSaid(target.kind === 'rule' ? 'Deleted the rule.' : `Deleted the ${target.kind === 'fine' ? 'fine ' : ''}policy ${target.item.name}.`);
      refresh();
    } catch (err) {
      setFailure((err as Error).message);
    }
  };

  const policyList = policies.data?.items ?? [];
  const fineList = fines.data?.items ?? [];
  const currency = fines.data?.currency ?? 'USD';
  const fineChoices = fineList.map((f) => ({ id: f.fine_policy_id, name: f.name }));
  const ruleList = rules.data?.items ?? [];
  const ruleChoices: Choices | null = choices.data
    ? { ...choices.data, policies: policyList.map((p) => ({ id: p.loan_policy_id, name: p.name })) }
    : null;

  return (
    <div className="max-w-5xl mx-auto">
      <div className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
        <div className="flex items-center gap-4 min-w-0 mb-3">
          <div className="p-3 bg-bark/10 rounded-lg shrink-0" aria-hidden="true"><Scale size={28} className="text-bark" /></div>
          <h1 className="text-2xl font-semibold text-ink">Circulation rules</h1>
        </div>
        <p className="text-sm text-archive leading-relaxed">
          Loan policies say how a copy may be lent. Rules choose a policy for each copy and patron. With no rule, copies
          are for use in the library only.
        </p>
      </div>

      <TimeZoneNotice orgId={orgId} />
      <p role="status" aria-live="polite" className="sr-only">{said}</p>
      {failure && <p role="alert" className="bg-semantic-error/10 border border-semantic-error/30 rounded-lg p-4 mb-4 text-semantic-error">{failure}</p>}

      <Section
        title="Loan policies"
        action={canManage && editingPolicy === null && (
          <button type="button" onClick={() => setEditingPolicy('new')} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Add a policy</button>
        )}
      >
        {editingPolicy !== null && (
          <PolicyForm key={editingPolicy === 'new' ? 'new' : editingPolicy.loan_policy_id} policy={editingPolicy === 'new' ? null : editingPolicy} finePolicies={fineChoices} onSave={savePolicy} onCancel={() => setEditingPolicy(null)} />
        )}
        {policies.isLoading ? <MadronaLoader label="Loading policies…" /> : policies.error ? (
          <p role="alert" className="text-sm text-semantic-error">Could not load the policies: {(policies.error as Error).message}</p>
        ) : policyList.length === 0 ? (
          <p className="text-sm text-archive">No policies yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">Loan policies</caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className={th}>Policy</th>
                  <th scope="col" className={th}>Lends for</th>
                  <th scope="col" className={th}>Terms</th>
                  <th scope="col" className={th}>Rules</th>
                  {canManage && <th scope="col" className={th}><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-lichen">
                {policyList.map((p) => (
                  <tr key={p.loan_policy_id}>
                    <th scope="row" className={`${td} text-left font-medium`}>
                      {p.name}
                      {p.description && <span className="block text-sm font-normal text-archive">{p.description}</span>}
                    </th>
                    <td className={td}>{lendsFor(p)}</td>
                    <td className={`${td} text-sm`}>
                      {policyTerms(p)}
                      {p.loanable && <span className="block text-archive">{p.fine_policy ? `Fines: ${p.fine_policy.name}` : 'Not fined'}</span>}
                    </td>
                    <td className={td}>{p.rule_count}</td>
                    {canManage && (
                      <td className={td}>
                        <div className="flex flex-wrap gap-2">
                          <button type="button" onClick={() => setEditingPolicy(p)} aria-label={`Change ${p.name}`} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Change</button>
                          <button type="button" onClick={() => setDeleting({ kind: 'policy', item: p })} aria-label={`Delete ${p.name}`} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>Delete</button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section
        title="Fine policies"
        intro={<p>What a loan is fined while overdue, for each day or hour, and charged if it is declared lost, in {currency}. A loan policy names the fine policy its loans are charged by; with none, they are never charged.</p>}
        action={canManage && editingFine === null && (
          <button type="button" onClick={() => setEditingFine('new')} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Add a fine policy</button>
        )}
      >
        {editingFine !== null && (
          <FinePolicyForm key={editingFine === 'new' ? 'new' : editingFine.fine_policy_id} policy={editingFine === 'new' ? null : editingFine} currency={currency} onSave={saveFine} onCancel={() => setEditingFine(null)} />
        )}
        {fines.isLoading ? <MadronaLoader label="Loading fine policies…" /> : fines.error ? (
          <p role="alert" className="text-sm text-semantic-error">Could not load the fine policies: {(fines.error as Error).message}</p>
        ) : fineList.length === 0 ? (
          <p className="text-sm text-archive">No fine policies: nothing is fined.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">Fine policies</caption>
              <thead className="bg-stone/50">
                <tr>
                  <th scope="col" className={th}>Fine policy</th>
                  <th scope="col" className={th}>Fines</th>
                  <th scope="col" className={th}>Loan policies</th>
                  {canManage && <th scope="col" className={th}><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-lichen">
                {fineList.map((f) => (
                  <tr key={f.fine_policy_id}>
                    <th scope="row" className={`${td} text-left font-medium`}>
                      {f.name}
                      {f.description && <span className="block text-sm font-normal text-archive">{f.description}</span>}
                    </th>
                    <td className={`${td} text-sm`}>
                      {finePolicySummary(f, currency)}
                      <span className="block text-archive">{lostPolicySummary(f, currency)}</span>
                    </td>
                    <td className={td}>{f.loan_policy_count}</td>
                    {canManage && (
                      <td className={td}>
                        <div className="flex flex-wrap gap-2">
                          <button type="button" onClick={() => setEditingFine(f)} aria-label={`Change ${f.name}`} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Change</button>
                          <button type="button" onClick={() => setDeleting({ kind: 'fine', item: f })} aria-label={`Delete ${f.name}`} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>Delete</button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section
        title="Rules"
        intro={(
          <>
            <p>
              Each rule names a shelving location (covering the locations below it), a patron category, a loan type and a
              material type, any of which can be &ldquo;any&rdquo;. The rule naming the most wins; between rules naming as
              many, one naming a loan type, then a location (the closer the stronger), then a patron category, then a
              material type. Rules are listed strongest first.
            </p>
            {!rules.isLoading && !hasFallback(ruleList) && (
              <p className="text-ink">Anything no rule covers is for use in the library only. Add a rule naming nothing to lend everything else.</p>
            )}
          </>
        )}
        action={canManage && editingRule === null && policyList.length > 0 && (
          <button type="button" onClick={() => setEditingRule('new')} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Add a rule</button>
        )}
      >
        {editingRule !== null && ruleChoices && (
          <RuleForm key={editingRule === 'new' ? 'new' : editingRule.rule_id} rule={editingRule === 'new' ? null : editingRule} choices={ruleChoices} onSave={saveRule} onCancel={() => setEditingRule(null)} />
        )}
        {rules.isLoading ? <MadronaLoader label="Loading rules…" /> : rules.error ? (
          <p role="alert" className="text-sm text-semantic-error">Could not load the rules: {(rules.error as Error).message}</p>
        ) : ruleList.length === 0 ? (
          <p className="text-sm text-archive">{policyList.length === 0 ? 'No rules yet. Add a loan policy first.' : 'No rules yet.'}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">Circulation rules, strongest first</caption>
              <thead className="bg-stone/50">
                <tr>
                  {MATCHERS.map((m) => <th key={m.key} scope="col" className={th}>{m.label}</th>)}
                  <th scope="col" className={th}>Loan policy</th>
                  {canManage && <th scope="col" className={th}><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-lichen">
                {ruleList.map((r) => (
                  <tr key={r.rule_id}>
                    {MATCHERS.map((m) => (
                      <td key={m.key} className={td}>{r[m.field]?.name ?? <span className="text-archive">Any</span>}</td>
                    ))}
                    <td className={td}>
                      {r.loan_policy.name}
                      {r.notes && <span className="block text-sm text-archive">{r.notes}</span>}
                    </td>
                    {canManage && (
                      <td className={td}>
                        <div className="flex flex-wrap gap-2">
                          <button type="button" onClick={() => setEditingRule(r)} aria-label={`Change the rule for ${ruleLabel(r)}`} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Change</button>
                          <button type="button" onClick={() => setDeleting({ kind: 'rule', item: r })} aria-label={`Delete the rule for ${ruleLabel(r)}`} className={`btn btn-tertiary min-h-[44px] text-semantic-error ${focusRing}`}>Delete</button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="Which rule applies?" intro={<p>Scan a copy, and a patron&apos;s card if you like, to see which rule and policy lend it.</p>}>
        <Tester orgId={orgId} />
      </Section>

      <ConfirmDialog
        isOpen={deleting !== null}
        onClose={() => setDeleting(null)}
        onConfirm={() => void remove()}
        title={deleting && deleting.kind !== 'rule' ? `Delete ${deleting.item.name}?` : 'Delete this rule?'}
        message={deleting?.kind === 'policy'
          ? 'A policy a rule chooses cannot be deleted; change those rules first.'
          : deleting?.kind === 'fine'
            ? 'A fine policy a loan policy names cannot be deleted; change those loan policies first. Fines it charged stay.'
            : 'Copies it covered fall to the next strongest rule, or to library use only.'}
        confirmText="Delete"
        confirmStyle="danger"
      />
    </div>
  );
}
