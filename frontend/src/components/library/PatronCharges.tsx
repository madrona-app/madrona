/**
 * PatronCharges — what a patron owes the library, on their page: their
 * balance, each charge (an overdue fine, a lost copy, or one staff added)
 * and what was paid, waived or cancelled of it. A lost copy that came back
 * may leave money owed back to the patron. Staff who lend
 * (library.circulation.edit) take payments and add charges; those who manage
 * circulation (library.circulation.manage) also waive, cancel and give money
 * back, or put it towards what the patron owes (a set-off: no money changes
 * hands). A payment, waiver or set-off covers the charges ticked, or all
 * they owe, oldest first; giving back covers all that is owed back, oldest
 * first.
 * Backend: routers/library_fines.py.
 */
import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  addLibraryCharge,
  cancelLibraryCharge,
  getLibraryCharges,
  libraryChargesQueryKey,
  libraryDeskPatronKey,
  payLibraryCharges,
  PAYMENT_METHODS,
  refundLibraryCharges,
  setOffLibraryCharges,
  waiveLibraryCharges,
  type LibraryCharge,
  type LibraryPaymentMethod,
} from '../../lib/api/library';
import { formatDateShort, formatNumber } from '@/lib/formatters';
import { batchSummary, chargeAbout, chargeName, formatMoney, parseMoney, refundSummary, setOffSummary } from './fineText';

const SHOWN = 50;
const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
type Show = 'owed' | 'settled' | 'refund_due' | 'all';
type Open = 'pay' | 'waive' | 'add' | 'refund' | 'set_off' | null;

function StepForm({ label, error, saving, submitLabel, onSubmit, onCancel, children }: {
  label: string;
  error: string;
  saving: boolean;
  submitLabel: string;
  onSubmit: () => Promise<void>;
  onCancel: () => void;
  children: ReactNode;
}) {
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!saving) void onSubmit();
  };
  return (
    <form onSubmit={submit} noValidate aria-label={label} className="border border-lichen rounded-lg p-4 mb-4 space-y-4">
      {error && <p role="alert" className="p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/30 text-sm text-semantic-error">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2">{children}</div>
      <div className="flex flex-wrap gap-3">
        <button type="submit" aria-disabled={saving || undefined} className={`btn btn-primary min-h-[44px] ${focusRing}`}>
          {saving ? 'Saving…' : submitLabel}
        </button>
        <button type="button" onClick={onCancel} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Cancel</button>
      </div>
    </form>
  );
}

function Labelled({ id, label, hint, children }: { id: string; label: string; hint?: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">{label}</label>
      {children}
      {hint && <p id={`${id}-hint`} className="text-xs text-archive mt-1">{hint}</p>}
    </div>
  );
}

export default function PatronCharges({ orgId, patronId, canEdit, canManage }: {
  orgId: string; patronId: string; canEdit: boolean; canManage: boolean;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [show, setShow] = useState<Show>('owed');
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<Open>(null);
  const [cancelling, setCancelling] = useState<LibraryCharge | null>(null);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  // The forms' fields.
  const [amount, setAmount] = useState('');
  const [method, setMethod] = useState<LibraryPaymentMethod>('cash');
  const [reference, setReference] = useState('');
  const [text, setText] = useState('');
  const [barcode, setBarcode] = useState('');

  const { data, isLoading, error: loadError } = useQuery({
    queryKey: [...libraryChargesQueryKey(orgId), 'patron', patronId, show],
    queryFn: () => getLibraryCharges(orgId, { patron_id: patronId, status: show, limit: SHOWN }),
  });
  const currency = data?.currency ?? 'USD';
  const balance = data?.balance ?? '0.00';
  const owes = Number(balance) > 0;
  const owedBack = data?.refund_due ?? '0.00';
  const isOwedBack = Number(owedBack) > 0;
  const atLimit = data?.fines_limit != null && Number(balance) >= Number(data.fines_limit);
  const charges = data?.items ?? [];
  const chosenOwed = charges.filter((c) => chosen.has(c.charge_id) && c.status === 'owed');
  const chosenTotal = chosenOwed.reduce((sum, c) => sum + Number(c.outstanding), 0).toFixed(2);
  const covers = chosenOwed.length
    ? `the ${formatNumber(chosenOwed.length)} charge${chosenOwed.length === 1 ? '' : 's'} ticked (${formatMoney(chosenTotal, currency)})`
    : `all they owe (${formatMoney(balance, currency)})`;
  // The most a set-off can be: the lesser of what is owed back and what it covers.
  const setOffMost = Math.min(Number(owedBack), Number(chosenOwed.length ? chosenTotal : balance)).toFixed(2);

  const begin = (which: Open) => {
    setOpen(which);
    setCancelling(null);
    setError('');
    setSaid('');
    setAmount(which === 'pay' ? (chosenOwed.length ? chosenTotal : balance) : which === 'refund' ? owedBack : '');
    setMethod('cash');
    setReference('');
    setText('');
    setBarcode('');
  };
  const done = (message: string) => {
    setSaid(message);
    setOpen(null);
    setCancelling(null);
    setChosen(new Set());
    setSaving(false);
    void queryClient.invalidateQueries({ queryKey: libraryChargesQueryKey(orgId) });
    void queryClient.invalidateQueries({ queryKey: libraryDeskPatronKey(orgId, patronId) });
  };
  const attempt = async (run: () => Promise<string>) => {
    setError('');
    setSaving(true);
    try {
      done(await run());
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };
  const chargeIds = chosenOwed.length ? chosenOwed.map((c) => c.charge_id) : undefined;

  const pay = async () => {
    const money = parseMoney(amount);
    if (!money) return setError(`Enter the amount paid in ${currency}, such as 2.50.`);
    await attempt(async () => {
      const out = await payLibraryCharges(orgId, {
        patron_id: patronId, charge_ids: chargeIds, amount: money, method,
        reference: reference.trim() || null, note: text.trim() || null,
      });
      return batchSummary('payment', out.amount, out.balance, out.currency);
    });
  };
  const waive = async () => {
    const money = amount.trim() ? parseMoney(amount) : null;
    if (amount.trim() && !money) return setError(`Enter the amount to waive in ${currency}, or leave it empty to waive all of it.`);
    if (!text.trim()) return setError('Say why it is waived.');
    await attempt(async () => {
      const out = await waiveLibraryCharges(orgId, { patron_id: patronId, charge_ids: chargeIds, amount: money, reason: text.trim() });
      return batchSummary('waiver', out.amount, out.balance, out.currency);
    });
  };
  const refund = async () => {
    const money = amount.trim() ? parseMoney(amount) : null;
    if (amount.trim() && !money) return setError(`Enter the amount given back in ${currency}, or leave it empty for all of it.`);
    await attempt(async () => {
      const out = await refundLibraryCharges(orgId, {
        patron_id: patronId, amount: money, method, reference: reference.trim() || null, note: text.trim() || null,
      });
      return refundSummary(out.amount, out.refund_due ?? '0.00', out.currency);
    });
  };
  const setOff = async () => {
    const money = amount.trim() ? parseMoney(amount) : null;
    if (amount.trim() && !money) return setError(`Enter the amount in ${currency}, or leave it empty for as much as can be.`);
    await attempt(async () => {
      const out = await setOffLibraryCharges(orgId, {
        patron_id: patronId, charge_ids: chargeIds, amount: money, note: text.trim() || null,
      });
      return setOffSummary(out.amount, out.balance, out.refund_due ?? '0.00', out.currency);
    });
  };
  const add = async () => {
    const money = parseMoney(amount);
    if (!money) return setError(`Enter the amount to charge in ${currency}, such as 2.50.`);
    if (!text.trim()) return setError('Say what the charge is for.');
    await attempt(async () => {
      const out = await addLibraryCharge(orgId, {
        patron_id: patronId, amount: money, description: text.trim(), ...(barcode.trim() ? { barcode: barcode.trim() } : {}),
      });
      return `Charged ${formatMoney(out.amount, currency)} for ${out.description}.`;
    });
  };
  const cancel = async () => {
    if (!cancelling) return;
    if (!text.trim()) return setError('Say why the charge was made in error.');
    await attempt(async () => {
      const out = await cancelLibraryCharge(orgId, cancelling.charge_id, text.trim());
      return `Cancelled ${formatMoney(out.cancelled, currency)} of ${chargeName(out)}.`;
    });
  };

  const toggle = (chargeId: string) => setChosen((now) => {
    const next = new Set(now);
    if (next.has(chargeId)) next.delete(chargeId); else next.add(chargeId);
    return next;
  });

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <p className="text-ink">
          {!data ? '' : owes ? <>Owes <strong>{formatMoney(balance, currency)}</strong></> : 'Owes nothing.'}
          {isOwedBack && (
            <span className="block text-sm text-ink">
              The library owes them <strong>{formatMoney(owedBack, currency)}</strong> back, paid for a lost copy that came back.
            </span>
          )}
          {atLimit && (
            <span className="block text-sm text-semantic-error">
              At or over the library&apos;s limit of {formatMoney(data!.fines_limit, currency)}: they can&apos;t borrow,
              renew or place holds until they pay it down.
            </span>
          )}
        </p>
        {canEdit && data && (
          <div className="flex flex-wrap gap-2">
            {owes && <button type="button" onClick={() => begin('pay')} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Take a payment</button>}
            {owes && canManage && <button type="button" onClick={() => begin('waive')} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Waive</button>}
            {isOwedBack && canManage && <button type="button" onClick={() => begin('refund')} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Give money back</button>}
            {isOwedBack && owes && canManage && <button type="button" onClick={() => begin('set_off')} className={`btn btn-secondary min-h-[44px] ${focusRing}`}>Put it towards what they owe</button>}
            <button type="button" onClick={() => begin('add')} className={`btn btn-tertiary min-h-[44px] ${focusRing}`}>Add a charge</button>
          </div>
        )}
      </div>

      {open === 'pay' && (
        <StepForm label="Take a payment" error={error} saving={saving} submitLabel="Record payment" onSubmit={pay} onCancel={() => setOpen(null)}>
          <p className="sm:col-span-2 text-sm text-archive">Towards {covers}, oldest first. Never more than is owed: give change.</p>
          <Labelled id={`${id}-amount`} label={`Amount paid (${currency})`}>
            <input id={`${id}-amount`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-method`} label="Paid by">
            <select id={`${id}-method`} value={method} onChange={(e) => setMethod(e.target.value as LibraryPaymentMethod)} className={fieldClass}>
              {PAYMENT_METHODS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </Labelled>
          <Labelled id={`${id}-reference`} label="Receipt or transaction number (optional)">
            <input id={`${id}-reference`} value={reference} maxLength={200} onChange={(e) => setReference(e.target.value)} className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-note`} label="Note (optional)">
            <input id={`${id}-note`} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} className={fieldClass} />
          </Labelled>
        </StepForm>
      )}
      {open === 'waive' && (
        <StepForm label="Waive charges" error={error} saving={saving} submitLabel="Waive" onSubmit={waive} onCancel={() => setOpen(null)}>
          <p className="sm:col-span-2 text-sm text-archive">Forgive some or all of {covers}, oldest first.</p>
          <Labelled id={`${id}-amount`} label={`Amount (${currency}, optional)`} hint="Leave empty for all of it.">
            <input id={`${id}-amount`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-describedby={`${id}-amount-hint`} className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-reason`} label="Why">
            <input id={`${id}-reason`} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} className={fieldClass} />
          </Labelled>
        </StepForm>
      )}
      {open === 'refund' && (
        <StepForm label="Give money back" error={error} saving={saving} submitLabel="Record giving it back" onSubmit={refund} onCancel={() => setOpen(null)}>
          <p className="sm:col-span-2 text-sm text-archive">
            Of the {formatMoney(owedBack, currency)} owed back to them, oldest first. Never more.
            {owes && (
              <> They owe {formatMoney(balance, currency)} too: to pay that with what is owed back instead, choose
              &ldquo;Put it towards what they owe&rdquo;.</>
            )}
          </p>
          <Labelled id={`${id}-amount`} label={`Amount given back (${currency}, optional)`} hint="Leave empty for all of it.">
            <input id={`${id}-amount`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-describedby={`${id}-amount-hint`} className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-method`} label="Given back by">
            <select id={`${id}-method`} value={method} onChange={(e) => setMethod(e.target.value as LibraryPaymentMethod)} className={fieldClass}>
              {PAYMENT_METHODS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </Labelled>
          <Labelled id={`${id}-reference`} label="Receipt or transaction number (optional)">
            <input id={`${id}-reference`} value={reference} maxLength={200} onChange={(e) => setReference(e.target.value)} className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-note`} label="Note (optional)">
            <input id={`${id}-note`} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} className={fieldClass} />
          </Labelled>
        </StepForm>
      )}
      {open === 'set_off' && (
        <StepForm label="Put it towards what they owe" error={error} saving={saving} submitLabel="Put it towards what they owe" onSubmit={setOff} onCancel={() => setOpen(null)}>
          <p className="sm:col-span-2 text-sm text-archive">
            Of the {formatMoney(owedBack, currency)} owed back to them, towards {covers}, oldest first. No money changes
            hands: what is owed back comes down, and what they owe comes down the same.
          </p>
          <Labelled id={`${id}-amount`} label={`Amount (${currency}, optional)`} hint={`Leave empty for as much as can be, ${formatMoney(setOffMost, currency)}.`}>
            <input id={`${id}-amount`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-describedby={`${id}-amount-hint`} className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-note`} label="Note (optional)">
            <input id={`${id}-note`} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} className={fieldClass} />
          </Labelled>
        </StepForm>
      )}
      {open === 'add' && (
        <StepForm label="Add a charge" error={error} saving={saving} submitLabel="Charge" onSubmit={add} onCancel={() => setOpen(null)}>
          <Labelled id={`${id}-amount`} label={`Amount (${currency})`}>
            <input id={`${id}-amount`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-what`} label="For">
            <input id={`${id}-what`} value={text} maxLength={500} onChange={(e) => setText(e.target.value)} placeholder="Replacement card" className={fieldClass} />
          </Labelled>
          <Labelled id={`${id}-barcode`} label="Copy's barcode (optional)" hint="If the charge is about a copy: a damaged cover, say.">
            <input id={`${id}-barcode`} value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off" aria-describedby={`${id}-barcode-hint`} className={fieldClass} />
          </Labelled>
        </StepForm>
      )}
      {cancelling && (
        <StepForm label={`Cancel ${chargeName(cancelling)}`} error={error} saving={saving} submitLabel="Cancel the charge" onSubmit={cancel} onCancel={() => setCancelling(null)}>
          <p className="sm:col-span-2 text-sm text-archive">
            For a charge made in error: what is still owed on it, {formatMoney(cancelling.outstanding, currency)}, is cancelled.
          </p>
          <Labelled id={`${id}-why`} label="Why it was made in error">
            <input id={`${id}-why`} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} className={fieldClass} />
          </Labelled>
        </StepForm>
      )}
      <p role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem] mb-3">{said}</p>

      <div className="flex flex-wrap items-end justify-between gap-3 mb-2">
        <div>
          <label htmlFor={`${id}-show`} className="block text-sm font-medium text-ink mb-1">Show</label>
          <select id={`${id}-show`} value={show} onChange={(e) => { setShow(e.target.value as Show); setChosen(new Set()); }} className={fieldClass}>
            <option value="owed">Owed</option>
            <option value="settled">Settled</option>
            <option value="refund_due">Owed back</option>
            <option value="all">All</option>
          </select>
        </div>
        <Link to={`/organizations/${orgId}/library/fines?patron=${patronId}`} className={`text-copper-dark underline rounded text-sm ${focusRing}`}>
          On the Fines page
        </Link>
      </div>
      {isLoading ? (
        <p className="text-sm text-archive">Loading charges…</p>
      ) : loadError ? (
        <p role="alert" className="text-sm text-semantic-error">Could not load charges: {(loadError as Error).message}</p>
      ) : charges.length === 0 ? (
        <p className="text-sm text-archive">
          {show === 'owed' ? 'Nothing owed.' : show === 'settled' ? 'No settled charges.' : show === 'refund_due' ? 'Nothing is owed back.' : 'No charges.'}
        </p>
      ) : (
        <ul className="divide-y divide-lichen">
          {charges.map((c) => {
            const about = chargeAbout(c);
            return (
              <li key={c.charge_id} className="py-3 flex flex-wrap gap-3">
                {canEdit && c.status === 'owed' && (
                  <input
                    type="checkbox"
                    checked={chosen.has(c.charge_id)}
                    onChange={() => toggle(c.charge_id)}
                    aria-label={`Choose ${chargeName(c)}${about ? `, ${about}` : ''}`}
                    className="mt-1"
                  />
                )}
                <div className="flex-1 min-w-[12rem]">
                  <p className="text-ink font-medium">{chargeName(c)}</p>
                  {about && <p className="text-sm text-archive">{about}</p>}
                  <p className="text-sm text-archive">Charged {formatDateShort(c.created_at)}{c.created_by ? ` by ${c.created_by}` : ''}</p>
                  {c.actions.length > 0 && (
                    <ul className="text-sm text-archive mt-1">
                      {c.actions.map((a) => (
                        <li key={a.action_id}>
                          {a.kind === 'found'
                            ? `${a.kind_label}: ${formatMoney(a.amount, currency)} no longer owed`
                            : `${a.kind_label} ${formatMoney(a.amount, currency)}`}
                          {a.method_label ? ` by ${a.method_label.toLowerCase()}` : ''}
                          {a.reference ? ` (${a.reference})` : ''}, {formatDateShort(a.created_at)}
                          {a.note ? `: ${a.note}` : ''}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="text-right">
                  <p className="text-ink">{formatMoney(c.amount, currency)}</p>
                  <p className={`text-sm ${c.status === 'owed' ? 'text-semantic-error font-medium' : 'text-archive'}`}>
                    {c.status === 'owed' ? `${formatMoney(c.outstanding, currency)} owed` : 'Settled'}
                  </p>
                  {Number(c.refund_due ?? 0) > 0 && (
                    <p className="text-sm text-ink font-medium">{formatMoney(c.refund_due, currency)} owed back</p>
                  )}
                  {canManage && c.status === 'owed' && Number(c.paid) === 0 && (
                    <button
                      type="button"
                      onClick={() => { setCancelling(c); setOpen(null); setText(''); setError(''); setSaid(''); }}
                      aria-label={`Cancel ${chargeName(c)}`}
                      className={`btn btn-tertiary min-h-[44px] text-sm ${focusRing}`}
                    >
                      Cancel charge
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {data && data.total > charges.length && (
        <p className="text-sm text-archive mt-2">{formatNumber(charges.length)} of {formatNumber(data.total)}.</p>
      )}
    </div>
  );
}
