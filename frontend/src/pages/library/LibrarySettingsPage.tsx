/**
 * Library > Settings.
 *
 * The library's MARC organization code (or ISIL). Exported MARC, and the
 * MARC harvesters collect from the public catalog, use it to name the
 * library: as the holder of each copy (852 $a, $5 on notes about copies), as
 * the owner of the record number (001, 003), and as the agency that made or
 * changed a record (040).
 *
 * Patron accounts in the public catalog: whether registered patrons may sign
 * in to it with an emailed link and see their loans, holds and requests; with
 * that, whether they may renew loans, place holds and request copies for the
 * reading room there, and what they are told when they request.
 *
 * The hold shelf: how many days the library is open that a copy put aside
 * for a hold waits to be collected.
 *
 * Notices to patrons by email: when a copy is ready to collect, before a
 * loan is due, after it was due (up to three), and what each ends with.
 *
 * Fines: the currency fines and charges are in, and the most a patron may
 * owe before they can't borrow, renew or place holds.
 *
 * Privacy: when a loan that has ended, or a hold that has closed, stops
 * naming the patron: within the hour, after some days, or never.
 *
 * Connections: where other library systems reach the public catalog, to give
 * them: its page, OAI-PMH, SRU and Z39.50; and a warning while the catalog
 * isn't public, when none of them answers.
 *
 * Covers: how many records have an ISBN and a cover, and a run in the
 * background looking covers up by ISBN for those without (services/library_covers.py).
 * Backend: routers/library_settings.py, services/library_privacy.py.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Copy, Settings } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  getLibraryCovers,
  libraryCoversQueryKey,
  startLibraryCoverRun,
  getLibraryConnections,
  getLibrarySettings,
  libraryConnectionsQueryKey,
  librarySettingsQueryKey,
  MARC_ORG_CODE_HINT,
  MARC_ORG_CODE_PATTERN,
  updateLibrarySettings,
  type LibrarySettings,
} from '../../lib/api/library';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import TimeZoneNotice from '../../components/library/TimeZoneNotice';
import { formatMoney, parseMoney } from '../../components/library/fineText';
import NoticeWording from '../../components/library/NoticeWording';
import SignInServiceForm from '../../components/library/SignInServiceForm';
import PublicCatalogSwitch from '../../components/library/PublicCatalogSwitch';
import { formatNumber } from '@/lib/formatters';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full max-w-xs px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink font-mono focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;

const CODE_LIST = 'https://www.loc.gov/marc/organizations/';

/** The code's form. Mounted once the settings have loaded, so the draft
 * starts from the saved code. */
function CodeForm({ orgId, saved, canManage }: { orgId: string; saved: string; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(saved);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: (code: string | null) => updateLibrarySettings(orgId, { marc_org_code: code }),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setDraft(next.marc_org_code ?? '');
      setError('');
      setStatus(next.marc_org_code
        ? `Saved. Records the library sends out now name it as ${next.marc_org_code}.`
        : 'Saved. Records the library sends out no longer carry a MARC organization code.');
    },
    onError: (err) => {
      setStatus('');
      setError(`The code could not be saved: ${getFriendlyErrorMessage(err)}`);
      inputRef.current?.focus();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    const code = draft.trim();
    if (code && !MARC_ORG_CODE_PATTERN.test(code)) {
      setStatus('');
      setError(MARC_ORG_CODE_HINT);
      inputRef.current?.focus();
      return;
    }
    setError('');
    if (code === saved) {
      setDraft(code);
      setStatus('No change to save.');
      return;
    }
    mutation.mutate(code || null);
  };

  const inputId = `${id}-code`;
  const helpId = `${id}-help`;
  const errorId = `${id}-error`;
  const readonlyId = `${id}-readonly`;
  const describedBy = [helpId, error ? errorId : '', canManage ? '' : readonlyId].filter(Boolean).join(' ');

  return (
    <>
      <form onSubmit={submit} noValidate className="space-y-3">
        <label htmlFor={inputId} className="block text-sm font-medium text-ink">
          MARC organization code
        </label>
        <div id={helpId} className="text-sm text-archive space-y-2">
          <p>
            Your library&apos;s code in the{' '}
            <a href={CODE_LIST} target="_blank" rel="noopener noreferrer" className={linkClass}>
              MARC Code List for Organizations (opens in a new tab)
            </a>
            , such as DLC, or its ISIL, such as DE-101. Leave it empty if the library has none.
          </p>
          <p>
            The records the library exports, and the ones union catalogs harvest from its public catalog, use the
            code to name the library: as the holder of each copy and of the notes about its copies, as the owner of
            the record number, and as the library that cataloged or changed the record.
          </p>
          <p>
            Changing the code changes every one of those records, so harvesters collect them all again.
          </p>
        </div>
        <input
          ref={inputRef}
          id={inputId}
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          readOnly={!canManage}
          maxLength={40}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={`${fieldClass}${error ? ' border-semantic-error' : ''}`}
        />
        {error && <p id={errorId} className="text-sm text-semantic-error">{error}</p>}
        {canManage ? (
          <button
            type="submit"
            className={`btn-primary text-sm min-h-[44px] ${focusRing}`}
            aria-disabled={mutation.isPending || undefined}
          >
            {mutation.isPending ? 'Saving…' : 'Save'}
          </button>
        ) : (
          <p id={readonlyId} className="text-sm text-accessible-gray">
            Changing this requires permission to manage the library's settings.
          </p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

const textareaClass =
  'w-full px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';

type CatalogFlags = Pick<LibrarySettings,
  | 'catalog_accounts_enabled' | 'catalog_pins_enabled' | 'catalog_renewals_enabled' | 'catalog_holds_enabled'
  | 'catalog_requests_enabled'>;

const DOINGS: { key: Exclude<keyof CatalogFlags, 'catalog_accounts_enabled'>; label: string; description: string }[] = [
  {
    key: 'catalog_pins_enabled',
    label: 'Sign in with their card number and PIN',
    description: 'As well as by emailed link, and choose their own PIN once signed in. Staff can set one on the patron’s page. Five wrong PINs in a row lock it for 15 minutes.',
  },
  {
    key: 'catalog_renewals_enabled',
    label: 'Renew their loans',
    description: 'By the circulation rules, as at the desk, and never while another patron’s hold waits for the title.',
  },
  {
    key: 'catalog_holds_enabled',
    label: 'Place and cancel holds',
    description: 'On titles the catalog shows. A copy on the shelf joins the list of copies to pull.',
  },
  {
    key: 'catalog_requests_enabled',
    label: 'Request copies to use in the reading room',
    description: 'Copies on the shelf that the catalog shows. Requests reach the reading-room desk marked as requested online.',
  },
];

function savedText(next: CatalogFlags): string {
  if (!next.catalog_accounts_enabled) return 'Saved. Patrons cannot sign in to the public catalog.';
  const doings = [
    next.catalog_pins_enabled && 'use a PIN',
    next.catalog_renewals_enabled && 'renew loans',
    next.catalog_holds_enabled && 'place holds',
    next.catalog_requests_enabled && 'request items',
  ].filter(Boolean) as string[];
  if (doings.length === 0) {
    return 'Saved. Registered patrons can sign in to the public catalog and see their loans, holds and requests.';
  }
  const all = ['sign in to the public catalog', 'see their account', ...doings];
  return `Saved. Registered patrons can ${all.slice(0, -1).join(', ')} and ${all[all.length - 1]}.`;
}

/** Patron accounts in the public catalog. Mounted once the settings have loaded. */
function CatalogAccountsForm({ orgId, saved, note, canManage }: {
  orgId: string;
  saved: CatalogFlags;
  note: string;
  canManage: boolean;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [flags, setFlags] = useState<CatalogFlags>(saved);
  const [draft, setDraft] = useState(note);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const on = flags.catalog_accounts_enabled;

  const mutation = useMutation({
    mutationFn: () => updateLibrarySettings(orgId, { ...flags, catalog_requests_note: draft.trim() || null }),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setDraft(next.catalog_requests_note ?? '');
      setError('');
      setStatus(savedText(next));
    },
    onError: (err) => {
      setStatus('');
      setError(`The settings could not be saved: ${getFriendlyErrorMessage(err)}`);
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    mutation.mutate();
  };

  return (
    <>
      <form onSubmit={submit} noValidate className="space-y-4">
        <div className="text-sm text-archive space-y-2">
          <p>
            Patrons the library has registered sign in to the public catalog with a link emailed to the address on
            their patron record or, if you allow it below, with their card number and PIN. There they see what they
            have on loan and when it is due, their holds and their reading-room requests.
          </p>
          <p>
            Only patrons whose registration is current and who aren&apos;t blocked can renew, hold or request. The
            public catalog itself is turned on in the Discover settings.
          </p>
        </div>
        <div className="flex items-start gap-2">
          <input
            id={`${id}-on`}
            type="checkbox"
            checked={on}
            onChange={(e) => setFlags((f) => ({ ...f, catalog_accounts_enabled: e.target.checked }))}
            disabled={!canManage}
            className="mt-1"
          />
          <label htmlFor={`${id}-on`} className="text-sm font-medium text-ink">
            Registered patrons can sign in to the public catalog
          </label>
        </div>
        <fieldset className="space-y-3 pl-6" aria-describedby={on ? undefined : `${id}-needs`}>
          <legend className="text-sm font-medium text-ink mb-1">What they can do there</legend>
          {!on && <p id={`${id}-needs`} className="text-xs text-archive">Turn on signing in first.</p>}
          {DOINGS.map((d) => (
            <div key={d.key} className="flex items-start gap-2">
              <input
                id={`${id}-${d.key}`}
                type="checkbox"
                checked={flags[d.key]}
                onChange={(e) => setFlags((f) => ({ ...f, [d.key]: e.target.checked }))}
                disabled={!canManage || !on}
                aria-describedby={`${id}-${d.key}-hint`}
                className="mt-1"
              />
              <div>
                <label htmlFor={`${id}-${d.key}`} className="text-sm text-ink">{d.label}</label>
                <p id={`${id}-${d.key}-hint`} className="text-xs text-archive">{d.description}</p>
              </div>
            </div>
          ))}
        </fieldset>
        <div>
          <label htmlFor={`${id}-note`} className="block text-sm font-medium text-ink mb-1">
            What patrons are told when they request (optional)
          </label>
          <textarea
            id={`${id}-note`}
            rows={3}
            maxLength={2000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            readOnly={!canManage}
            aria-describedby={`${id}-note-hint`}
            className={textareaClass}
          />
          <p id={`${id}-note-hint`} className="text-xs text-archive mt-1">
            For example, when requested items are fetched and how long they are kept at the desk.
          </p>
        </div>
        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        {canManage ? (
          <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} aria-disabled={mutation.isPending || undefined}>
            {mutation.isPending ? 'Saving…' : 'Save catalog account settings'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage the library's settings.</p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

/** How long copies wait on the hold shelf. Mounted once the settings have loaded. */
function HoldShelfForm({ orgId, days, canManage }: { orgId: string; days: number; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(String(days));
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: (value: number) => updateLibrarySettings(orgId, { hold_pickup_days: value }),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setDraft(String(next.hold_pickup_days));
      setError('');
      setStatus(`Saved. Copies put aside from now on wait ${next.hold_pickup_days} open day${next.hold_pickup_days === 1 ? '' : 's'}.`);
    },
    onError: (err) => {
      setStatus('');
      setError(`The setting could not be saved: ${getFriendlyErrorMessage(err)}`);
      inputRef.current?.focus();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    const value = Number(draft);
    if (!Number.isInteger(value) || value < 1 || value > 60) {
      setStatus('');
      setError('Enter a whole number of days, from 1 to 60.');
      inputRef.current?.focus();
      return;
    }
    mutation.mutate(value);
  };

  return (
    <>
      <form onSubmit={submit} noValidate className="space-y-4">
        <p className="text-sm text-archive">
          A copy put aside for a hold waits on the hold shelf for this many days the library is open, not counting the
          day it is put aside; the days it is closed are on the Calendar page. After that, clearing the hold shelf lets
          it go to the next hold. Copies already on the shelf keep the day they were given.
        </p>
        <div>
          <label htmlFor={`${id}-days`} className="block text-sm font-medium text-ink mb-1">Days on the hold shelf</label>
          <input
            id={`${id}-days`}
            ref={inputRef}
            type="number"
            min={1}
            max={60}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            readOnly={!canManage}
            aria-invalid={error ? true : undefined}
            className={fieldClass}
          />
        </div>
        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        {canManage ? (
          <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} aria-disabled={mutation.isPending || undefined}>
            {mutation.isPending ? 'Saving…' : 'Save hold shelf days'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage the library's settings.</p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

type NoticeFlags = Pick<LibrarySettings,
  'notices_hold_ready' | 'notices_due_soon_days' | 'notices_overdue_days' | 'notices_lost' | 'notices_footer'>;

const OVERDUE_ORDINALS = ['First', 'Second', 'Third'];

/** Notices to patrons. Mounted once the settings have loaded. */
function NoticesForm({ orgId, saved, canManage }: { orgId: string; saved: NoticeFlags; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const soonRef = useRef<HTMLInputElement>(null);
  const overdueRefs = useRef<(HTMLInputElement | null)[]>([]);
  const [ready, setReady] = useState(saved.notices_hold_ready);
  const [soon, setSoon] = useState(saved.notices_due_soon_days ? String(saved.notices_due_soon_days) : '');
  const [overdue, setOverdue] = useState<string[]>(
    [0, 1, 2].map((i) => (saved.notices_overdue_days[i] ? String(saved.notices_overdue_days[i]) : '')),
  );
  const [lost, setLost] = useState(saved.notices_lost);
  const [footer, setFooter] = useState(saved.notices_footer ?? '');
  const [errors, setErrors] = useState<{ soon?: string; overdue?: string }>({});
  const [failure, setFailure] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: (body: Partial<LibrarySettings>) => updateLibrarySettings(orgId, body),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setOverdue([0, 1, 2].map((i) => (next.notices_overdue_days[i] ? String(next.notices_overdue_days[i]) : '')));
      setFooter(next.notices_footer ?? '');
      setFailure('');
      const on = [
        next.notices_hold_ready && 'when a copy is ready to collect',
        next.notices_due_soon_days && `${next.notices_due_soon_days} day${next.notices_due_soon_days === 1 ? '' : 's'} before a loan is due`,
        next.notices_overdue_days.length > 0 && `${next.notices_overdue_days.join(', ')} days after a loan was due`,
        next.notices_lost && 'when a loan is declared lost',
      ].filter(Boolean);
      setStatus(on.length ? `Saved. Patrons are emailed ${on.join('; ')}.` : 'Saved. No notices are sent.');
    },
    onError: (err) => {
      setStatus('');
      setFailure(`The notice settings could not be saved: ${getFriendlyErrorMessage(err)}`);
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    const found: { soon?: string; overdue?: string } = {};
    const soonDays = soon.trim() ? Number(soon) : null;
    if (soonDays !== null && (!Number.isInteger(soonDays) || soonDays < 1 || soonDays > 14)) {
      found.soon = 'Enter a whole number of days, from 1 to 14, or leave it empty.';
    }
    const days = overdue.map((d) => d.trim()).filter(Boolean).map(Number);
    if (days.some((d) => !Number.isInteger(d) || d < 1 || d > 365)) {
      found.overdue = 'Enter whole numbers of days, from 1 to 365, or leave them empty.';
    } else if (new Set(days).size !== days.length) {
      found.overdue = 'Choose a different day for each overdue notice.';
    }
    setErrors(found);
    setStatus('');
    if (found.soon) { soonRef.current?.focus(); return; }
    if (found.overdue) { overdueRefs.current.find((el) => el && el.value.trim())?.focus(); return; }
    mutation.mutate({
      notices_hold_ready: ready,
      notices_due_soon_days: soonDays,
      notices_overdue_days: days,
      notices_lost: lost,
      notices_footer: footer.trim() || null,
    });
  };

  return (
    <>
      <form onSubmit={submit} noValidate className="space-y-5">
        <p className="text-sm text-archive">
          Notices go by email to the address on the patron&apos;s record, one email for a patron&apos;s notices of one
          kind, between 7 in the morning and 9 at night, library time. Patrons with no email address are listed on the
          Notices page for the desk to tell another way. Each notice is off until it is turned on here.
        </p>
        <div className="flex items-start gap-2">
          <input
            id={`${id}-ready`}
            type="checkbox"
            checked={ready}
            onChange={(e) => setReady(e.target.checked)}
            disabled={!canManage}
            aria-describedby={`${id}-ready-hint`}
            className="mt-1"
          />
          <div>
            <label htmlFor={`${id}-ready`} className="text-sm font-medium text-ink">When a copy is ready to collect</label>
            <p id={`${id}-ready-hint`} className="text-xs text-archive">Once, when a copy is put aside for the patron&apos;s hold, with the last day to collect it.</p>
          </div>
        </div>
        <div>
          <label htmlFor={`${id}-soon`} className="block text-sm font-medium text-ink mb-1">Days before a loan is due (optional)</label>
          <input
            id={`${id}-soon`}
            ref={soonRef}
            type="number"
            min={1}
            max={14}
            value={soon}
            onChange={(e) => setSoon(e.target.value)}
            readOnly={!canManage}
            aria-invalid={errors.soon ? true : undefined}
            aria-describedby={`${id}-soon-hint${errors.soon ? ` ${id}-soon-error` : ''}`}
            className={fieldClass}
          />
          <p id={`${id}-soon-hint`} className="text-xs text-archive mt-1">
            Empty: no reminder. Not for loans counted in hours, nor for a loan lent after the reminder would go.
          </p>
          {errors.soon && <p id={`${id}-soon-error`} className="text-sm text-semantic-error mt-1">{errors.soon}</p>}
        </div>
        <fieldset aria-describedby={`${id}-overdue-hint${errors.overdue ? ` ${id}-overdue-error` : ''}`}>
          <legend className="text-sm font-medium text-ink mb-1">Overdue notices: days after the due day (optional)</legend>
          <p id={`${id}-overdue-hint`} className="text-xs text-archive mb-2">
            Up to three, one email each. A loan already past more than one of them gets only the latest.
          </p>
          <div className="flex flex-wrap gap-4">
            {OVERDUE_ORDINALS.map((label, i) => (
              <div key={label}>
                <label htmlFor={`${id}-overdue-${i}`} className="block text-sm text-ink mb-1">{label}</label>
                <input
                  id={`${id}-overdue-${i}`}
                  ref={(el) => { overdueRefs.current[i] = el; }}
                  type="number"
                  min={1}
                  max={365}
                  value={overdue[i]}
                  onChange={(e) => setOverdue((o) => o.map((v, j) => (j === i ? e.target.value : v)))}
                  readOnly={!canManage}
                  aria-invalid={errors.overdue ? true : undefined}
                  className={`${fieldClass} w-28`}
                />
              </div>
            ))}
          </div>
          {errors.overdue && <p id={`${id}-overdue-error`} className="text-sm text-semantic-error mt-1">{errors.overdue}</p>}
        </fieldset>
        <div className="flex items-start gap-2">
          <input
            id={`${id}-lost`}
            type="checkbox"
            checked={lost}
            onChange={(e) => setLost(e.target.checked)}
            disabled={!canManage}
            aria-describedby={`${id}-lost-hint`}
            className="mt-1"
          />
          <div>
            <label htmlFor={`${id}-lost`} className="text-sm font-medium text-ink">When a loan is declared lost</label>
            <p id={`${id}-lost-hint`} className="text-xs text-archive">
              Once, by staff or automatically, with what the patron was charged and what is refunded if the copy comes
              back. Only for loans declared lost in the week before.
            </p>
          </div>
        </div>
        <div>
          <label htmlFor={`${id}-footer`} className="block text-sm font-medium text-ink mb-1">What every notice ends with (optional)</label>
          <textarea
            id={`${id}-footer`}
            rows={3}
            maxLength={2000}
            value={footer}
            onChange={(e) => setFooter(e.target.value)}
            readOnly={!canManage}
            aria-describedby={`${id}-footer-hint`}
            className={textareaClass}
          />
          <p id={`${id}-footer-hint`} className="text-xs text-archive mt-1">For example, the library&apos;s opening hours, address and telephone.</p>
        </div>
        {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
        {canManage ? (
          <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} aria-disabled={mutation.isPending || undefined}>
            {mutation.isPending ? 'Saving…' : 'Save notice settings'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage the library's settings.</p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

type Forget = 'soon' | 'days' | 'never';

/** "within the hour after they end", "30 days after they end", or null for never. */
function forgetText(days: number | null): string | null {
  if (days === null) return null;
  return days === 0 ? 'within the hour after they end' : `${days} ${days === 1 ? 'day' : 'days'} after they end`;
}

function PrivacyForm({ orgId, saved, canManage }: { orgId: string; saved: number | null; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const daysRef = useRef<HTMLInputElement>(null);
  const [forget, setForget] = useState<Forget>(saved === null ? 'never' : saved === 0 ? 'soon' : 'days');
  const [days, setDays] = useState(saved && saved > 0 ? String(saved) : '30');
  const [error, setError] = useState('');
  const [failure, setFailure] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: (body: Partial<LibrarySettings>) => updateLibrarySettings(orgId, body),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setFailure('');
      const when = forgetText(next.anonymize_after_days ?? null);
      setStatus(when
        ? `Saved. Loans and holds stop naming the patron ${when}.`
        : 'Saved. Loans and holds keep naming the patron: each patron’s history is kept.');
    },
    onError: (err) => {
      setStatus('');
      setFailure(`The privacy setting could not be saved: ${getFriendlyErrorMessage(err)}`);
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    setStatus('');
    if (forget === 'days') {
      const n = Number(days.trim());
      if (!/^\d+$/.test(days.trim()) || n < 1 || n > 3650) {
        setError('Enter a whole number of days, 1 to 3650.');
        daysRef.current?.focus();
        return;
      }
      setError('');
      mutation.mutate({ anonymize_after_days: n });
      return;
    }
    setError('');
    mutation.mutate({ anonymize_after_days: forget === 'soon' ? 0 : null });
  };

  const options: [Forget, string][] = [
    ['soon', 'Within the hour after it ends'],
    ['days', 'A number of days after it ends'],
    ['never', 'Never: keep each patron’s history'],
  ];
  return (
    <>
      <form onSubmit={submit} noValidate className="space-y-5">
        <p className="text-sm text-archive">
          What a patron borrowed is private. A loan that has ended, and a hold that has closed, can stop naming the
          patron. The statistics still count it: what was lent, when and where, the patron&apos;s category when they
          borrowed, and a code that tells one borrower from another without saying who. A loan with a charge still owed,
          or money owed back, keeps the patron until it is settled, and a copy declared lost until it is found. Charges
          keep naming the patron, as the library&apos;s accounts, and reading-room requests are kept for the security of
          the collection.
        </p>
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-2">When a loan or hold stops naming the patron</legend>
          <div className="space-y-2">
            {options.map(([value, label]) => (
              <div key={value} className="flex items-center gap-2">
                <input
                  type="radio"
                  id={`${id}-forget-${value}`}
                  name={`${id}-forget`}
                  value={value}
                  checked={forget === value}
                  onChange={() => { setForget(value); setError(''); setStatus(''); }}
                  disabled={!canManage}
                  className="h-4 w-4"
                />
                <label htmlFor={`${id}-forget-${value}`} className="text-sm text-ink">{label}</label>
              </div>
            ))}
          </div>
        </fieldset>
        {forget === 'days' && (
          <div className="max-w-xs">
            <label htmlFor={`${id}-days`} className="block text-sm font-medium text-ink mb-1">Days after it ends</label>
            <input
              id={`${id}-days`}
              ref={daysRef}
              inputMode="numeric"
              value={days}
              onChange={(e) => setDays(e.target.value)}
              readOnly={!canManage}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? `${id}-days-error` : undefined}
              className={fieldClass}
            />
            {error && <p id={`${id}-days-error`} className="text-sm text-semantic-error mt-1">{error}</p>}
          </div>
        )}
        {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
        {canManage ? (
          <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} aria-disabled={mutation.isPending || undefined}>
            {mutation.isPending ? 'Saving…' : 'Save privacy setting'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage the library's settings.</p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

type Keep = 'days' | 'forever';

/** How long the log of staff shown patrons' details keeps a day (services/library_reads.py). */
function ReadsKeptForm({ orgId, saved, canManage }: { orgId: string; saved: number | null; canManage: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const daysRef = useRef<HTMLInputElement>(null);
  const [keep, setKeep] = useState<Keep>(saved === null ? 'forever' : 'days');
  const [days, setDays] = useState(String(saved ?? 365));
  const [error, setError] = useState('');
  const [failure, setFailure] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: (body: Partial<LibrarySettings>) => updateLibrarySettings(orgId, body),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setFailure('');
      const kept = next.patron_reads_kept_days ?? null;
      setStatus(kept === null
        ? 'Saved. The log keeps every day.'
        : `Saved. The log keeps each day for ${kept} ${kept === 1 ? 'day' : 'days'}.`);
    },
    onError: (err) => {
      setStatus('');
      setFailure(`How long the log keeps could not be saved: ${getFriendlyErrorMessage(err)}`);
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    setStatus('');
    if (keep === 'days') {
      const n = Number(days.trim());
      if (!/^\d+$/.test(days.trim()) || n < 1 || n > 3650) {
        setError('Enter a whole number of days, 1 to 3650.');
        daysRef.current?.focus();
        return;
      }
      setError('');
      mutation.mutate({ patron_reads_kept_days: n });
      return;
    }
    setError('');
    mutation.mutate({ patron_reads_kept_days: null });
  };

  const options: [Keep, string][] = [
    ['days', 'For a number of days'],
    ['forever', 'For good'],
  ];
  return (
    <>
      <form onSubmit={submit} noValidate aria-label="How long the log of who saw patrons' details keeps" className="space-y-5">
        <p className="text-sm text-archive">
          Each time staff are shown a patron&apos;s details, the{' '}
          <Link to={`/organizations/${orgId}/library/patron-reads`} className={`text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`}>
            log of who saw them
          </Link>{' '}
          says who, whose, what and on what day. Older days are deleted within the hour after they pass this.
        </p>
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-2">How long the log keeps a day</legend>
          <div className="space-y-2">
            {options.map(([value, label]) => (
              <div key={value} className="flex items-center gap-2">
                <input
                  type="radio"
                  id={`${id}-keep-${value}`}
                  name={`${id}-keep`}
                  value={value}
                  checked={keep === value}
                  onChange={() => { setKeep(value); setError(''); setStatus(''); }}
                  disabled={!canManage}
                  className="h-4 w-4"
                />
                <label htmlFor={`${id}-keep-${value}`} className="text-sm text-ink">{label}</label>
              </div>
            ))}
          </div>
        </fieldset>
        {keep === 'days' && (
          <div className="max-w-xs">
            <label htmlFor={`${id}-kept-days`} className="block text-sm font-medium text-ink mb-1">Days</label>
            <input
              id={`${id}-kept-days`}
              ref={daysRef}
              inputMode="numeric"
              value={days}
              onChange={(e) => setDays(e.target.value)}
              readOnly={!canManage}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? `${id}-kept-days-error` : undefined}
              className={fieldClass}
            />
            {error && <p id={`${id}-kept-days-error`} className="text-sm text-semantic-error mt-1">{error}</p>}
          </div>
        )}
        {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
        {canManage ? (
          <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} aria-disabled={mutation.isPending || undefined}>
            {mutation.isPending ? 'Saving…' : 'Save how long the log keeps'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage the library's settings.</p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

function FinesForm({ orgId, saved, canManage }: {
  orgId: string; saved: { currency: string; fines_limit: string | null }; canManage: boolean;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const currencyRef = useRef<HTMLInputElement>(null);
  const limitRef = useRef<HTMLInputElement>(null);
  const [currency, setCurrency] = useState(saved.currency);
  const [limit, setLimit] = useState(saved.fines_limit ?? '');
  const [errors, setErrors] = useState<{ currency?: string; limit?: string }>({});
  const [failure, setFailure] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: (body: Partial<LibrarySettings>) => updateLibrarySettings(orgId, body),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setCurrency(next.currency);
      setLimit(next.fines_limit ?? '');
      setFailure('');
      setStatus(next.fines_limit
        ? `Saved. Patrons who owe ${formatMoney(next.fines_limit, next.currency)} or more can't borrow, renew or place holds.`
        : `Saved. Fines are in ${next.currency}, and what a patron owes never stops them borrowing.`);
    },
    onError: (err) => {
      setStatus('');
      setFailure(`The fine settings could not be saved: ${getFriendlyErrorMessage(err)}`);
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mutation.isPending) return;
    const found: { currency?: string; limit?: string } = {};
    const code = currency.trim().toUpperCase();
    if (!/^[A-Z]{3}$/.test(code)) found.currency = 'Enter the currency’s three-letter code, such as USD, GBP or EUR.';
    const amount = limit.trim() ? parseMoney(limit) : null;
    if (limit.trim() && !amount) found.limit = 'Enter an amount more than 0, such as 10.00, or leave it empty for no limit.';
    setErrors(found);
    setStatus('');
    if (found.currency) { currencyRef.current?.focus(); return; }
    if (found.limit) { limitRef.current?.focus(); return; }
    mutation.mutate({ currency: code, fines_limit: amount });
  };

  return (
    <>
      <form onSubmit={submit} noValidate className="space-y-5">
        <p className="text-sm text-archive">
          What loans are fined is set by fine policies, on the Circulation rules page. Fines are charged when a late copy
          is checked in or renewed. Payments are taken, and other charges added, on the patron&apos;s page; the Fines page
          lists what is owed and what came in.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor={`${id}-currency`} className="block text-sm font-medium text-ink mb-1">Currency</label>
            <input
              id={`${id}-currency`}
              ref={currencyRef}
              value={currency}
              maxLength={3}
              onChange={(e) => setCurrency(e.target.value)}
              readOnly={!canManage}
              autoComplete="off"
              aria-invalid={errors.currency ? true : undefined}
              aria-describedby={`${id}-currency-hint${errors.currency ? ` ${id}-currency-error` : ''}`}
              className={`${fieldClass} uppercase`}
            />
            <p id={`${id}-currency-hint`} className="text-xs text-archive mt-1">Its three-letter code: USD, GBP, EUR, CAD.</p>
            {errors.currency && <p id={`${id}-currency-error`} className="text-sm text-semantic-error mt-1">{errors.currency}</p>}
          </div>
          <div>
            <label htmlFor={`${id}-limit`} className="block text-sm font-medium text-ink mb-1">Most a patron may owe (optional)</label>
            <input
              id={`${id}-limit`}
              ref={limitRef}
              inputMode="decimal"
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
              readOnly={!canManage}
              aria-invalid={errors.limit ? true : undefined}
              aria-describedby={`${id}-limit-hint${errors.limit ? ` ${id}-limit-error` : ''}`}
              className={fieldClass}
            />
            <p id={`${id}-limit-hint`} className="text-xs text-archive mt-1">
              Owing this or more, they can&apos;t borrow, renew or place holds until they pay it down. They can always
              return. Empty: no limit.
            </p>
            {errors.limit && <p id={`${id}-limit-error`} className="text-sm text-semantic-error mt-1">{errors.limit}</p>}
          </div>
        </div>
        {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
        {canManage ? (
          <button type="submit" className={`btn-primary text-sm min-h-[44px] ${focusRing}`} aria-disabled={mutation.isPending || undefined}>
            {mutation.isPending ? 'Saving…' : 'Save fine settings'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage the library's settings.</p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

/** A value to give out, and a button that copies it. */
function CopyValue({ value, what, onCopied }: { value: string; what: string; onCopied: (message: string) => void }) {
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      onCopied(`Copied the ${what}.`);
    } catch {
      onCopied(`The ${what} could not be copied: select it and copy it instead.`);
    }
  }
  return (
    <div className="flex items-start gap-2">
      <code className="min-w-0 break-all px-2 py-1 rounded bg-lichen/20 text-sm text-ink font-mono select-all">{value}</code>
      <button
        type="button"
        onClick={copy}
        aria-label={`Copy the ${what}`}
        className={`shrink-0 inline-flex items-center gap-1 px-2 py-1 text-xs text-copper-dark border border-lichen rounded hover:bg-lichen/20 ${focusRing}`}
      >
        <Copy size={14} aria-hidden="true" />
        Copy
      </button>
    </div>
  );
}

/** Where other library systems reach the public catalog. Read only: the
 * addresses come from where Madrona runs, and the catalog's switch is the
 * portal's. */
function Connections({ orgId }: { orgId: string }) {
  const [status, setStatus] = useState('');
  const connections = useQuery({
    queryKey: libraryConnectionsQueryKey(orgId),
    queryFn: () => getLibraryConnections(orgId),
    enabled: !!orgId,
  });
  if (connections.isLoading) return <MadronaLoader />;
  if (connections.isError || !connections.data) {
    return (
      <p role="alert" className="text-sm text-semantic-error">
        The connections could not be loaded: {getFriendlyErrorMessage(connections.error)}
      </p>
    );
  }
  const c = connections.data;
  return (
    <>
      <p className="text-sm text-accessible-gray">
        Other library systems (interlibrary loan, union catalogs, cataloging clients) can search the public catalog and
        collect its records. Give them these. They see only what the public catalog shows.
      </p>
      {!c.catalog_public && (
        <p className="p-3 rounded-lg bg-semantic-warning/10 border border-semantic-warning/30 text-sm text-ink">
          The public catalog is off, so none of these answers yet. It is turned on in the portal&apos;s settings
          (Discover), where the Library catalog is switched on.
        </p>
      )}
      <dl className="space-y-4">
        <div>
          <dt className="text-sm font-medium text-ink mb-1">The public catalog</dt>
          <dd><CopyValue value={c.catalog_url} what="public catalog's address" onCopied={setStatus} /></dd>
        </div>
        <div>
          <dt className="text-sm font-medium text-ink mb-1">OAI-PMH, for harvesting records</dt>
          <dd className="space-y-1">
            <CopyValue value={c.oai_pmh_url} what="OAI-PMH address" onCopied={setStatus} />
            <p className="text-xs text-archive">Records as MARC 21 (marc21) or Dublin Core (oai_dc).</p>
          </dd>
        </div>
        <div>
          <dt className="text-sm font-medium text-ink mb-1">SRU, for searching</dt>
          <dd className="space-y-1">
            <CopyValue value={c.sru_url} what="SRU address" onCopied={setStatus} />
            <p className="text-xs text-archive">Versions 1.1 and 1.2, with CQL; records as MARCXML or Dublin Core.</p>
          </dd>
        </div>
        <div>
          <dt className="text-sm font-medium text-ink mb-1">Z39.50, for searching</dt>
          <dd className="space-y-2">
            <div className="text-sm text-ink">
              <span className="block text-xs text-archive">Host and port</span>
              {c.z3950.address ? (
                <CopyValue value={c.z3950.address} what="Z39.50 host and port" onCopied={setStatus} />
              ) : (
                <>
                  This server&apos;s address, port <strong className="font-mono">{c.z3950.port}</strong>
                </>
              )}
            </div>
            <div className="text-sm text-ink">
              <span className="block text-xs text-archive">Database</span>
              <CopyValue value={c.z3950.database} what="Z39.50 database" onCopied={setStatus} />
            </div>
            <p className="text-xs text-archive">
              Bib-1 searches; records as MARC 21 (UTF-8), MARCXML or SUTRS. The Z39.50 server runs apart from the rest
              of Madrona; whoever runs Madrona starts it (the z3950 service).
            </p>
          </dd>
        </div>
      </dl>
      <div role="status" aria-live="polite" className="text-sm text-ink min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

/** Covers by ISBN: how far the catalog has got, and a run for the rest. */
function Covers({ orgId, canRun }: { orgId: string; canRun: boolean }) {
  const queryClient = useQueryClient();
  const [said, setSaid] = useState('');
  const covers = useQuery({ queryKey: libraryCoversQueryKey(orgId), queryFn: () => getLibraryCovers(orgId), enabled: !!orgId });
  const run = useMutation({
    mutationFn: () => startLibraryCoverRun(orgId),
    onSuccess: (r) => {
      setSaid(r.queued
        ? 'Looking covers up in the background. Come back later to see how far it has got.'
        : 'Every record with an ISBN has a cover, or was looked up lately.');
      void queryClient.invalidateQueries({ queryKey: libraryCoversQueryKey(orgId) });
    },
    onError: (err) => setSaid(`Covers could not be looked up: ${getFriendlyErrorMessage(err)}`),
  });
  if (covers.isLoading) return <MadronaLoader />;
  if (covers.isError || !covers.data) {
    return (
      <p role="alert" className="text-sm text-semantic-error">
        Covers could not be loaded: {getFriendlyErrorMessage(covers.error)}
      </p>
    );
  }
  const c = covers.data;
  if (!c.enabled) {
    return (
      <p className="text-sm text-accessible-gray">
        Covers by ISBN are turned off on this server. Add covers to a record from the media library instead.
      </p>
    );
  }
  return (
    <>
      <p className="text-sm text-accessible-gray">
        Records with an ISBN and no cover can get one from {c.source}. Madrona fetches each cover once and keeps it with
        the record&apos;s media; only the ISBN is sent, and readers&apos; browsers never ask {c.source} for anything.
      </p>
      <p className="text-sm text-ink">
        {formatNumber(c.with_cover)} {c.with_cover === 1 ? 'record has' : 'records have'} a cover.{' '}
        {formatNumber(c.with_isbn)} {c.with_isbn === 1 ? 'has' : 'have'} an ISBN; {formatNumber(c.to_check)}{' '}
        without a cover {c.to_check === 1 ? 'is' : 'are'} still to look up.
      </p>
      {canRun && (
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => run.mutate()}
            disabled={run.isPending || c.to_check === 0}
            className={`px-3 py-2 text-sm border border-lichen rounded-lg text-ink hover:bg-lichen/20 disabled:opacity-60 ${focusRing}`}
          >
            Look up covers
          </button>
          <span className="text-xs text-archive">
            Up to {formatNumber(c.per_run)} records a run, a few seconds apart, as {c.source} asks.
          </span>
        </div>
      )}
      <div role="status" aria-live="polite" className="text-sm text-ink min-h-[1.25rem]">{said}</div>
    </>
  );
}

export default function LibrarySettingsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const { hasPermission } = usePermissions();
  // The library's own settings: library.manage, or the organization's settings permission.
  const canManage = hasPermission('library.manage') || hasPermission('org.manage_settings');
  const settings = useQuery({
    queryKey: librarySettingsQueryKey(orgId),
    queryFn: () => getLibrarySettings(orgId),
    enabled: !!orgId,
  });

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">
      <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
        <Settings size={22} aria-hidden="true" className="text-bark" />
        Library settings
      </h1>
      <TimeZoneNotice orgId={orgId} />

      <section aria-labelledby={`${id}-heading`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-heading`} className="text-lg font-semibold text-ink">MARC organization code</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.isLoading ? (
            <MadronaLoader />
          ) : settings.isError ? (
            <p role="alert" className="text-sm text-semantic-error">
              The settings could not be loaded: {getFriendlyErrorMessage(settings.error)}
            </p>
          ) : (
            <CodeForm
              orgId={orgId}
              saved={settings.data?.marc_org_code ?? ''}
              canManage={canManage}
            />
          )}
        </div>
      </section>

      <section aria-labelledby={`${id}-public`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-public`} className="text-lg font-semibold text-ink">The public catalog</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          <PublicCatalogSwitch orgId={orgId} />
        </div>
      </section>

      <section aria-labelledby={`${id}-requests`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-requests`} className="text-lg font-semibold text-ink">Patron accounts in the public catalog</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.data && (
            <CatalogAccountsForm
              orgId={orgId}
              saved={{
                catalog_accounts_enabled: !!settings.data.catalog_accounts_enabled,
                catalog_pins_enabled: !!settings.data.catalog_pins_enabled,
                catalog_renewals_enabled: !!settings.data.catalog_renewals_enabled,
                catalog_holds_enabled: !!settings.data.catalog_holds_enabled,
                catalog_requests_enabled: !!settings.data.catalog_requests_enabled,
              }}
              note={settings.data.catalog_requests_note ?? ''}
              canManage={canManage}
            />
          )}
        </div>
      </section>

      <section aria-labelledby={`${id}-sign-in-service`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-sign-in-service`} className="text-lg font-semibold text-ink">Signing in with another service</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.data && (
            <SignInServiceForm
              orgId={orgId}
              saved={settings.data}
              accountsOn={!!settings.data.catalog_accounts_enabled}
              canManage={canManage}
            />
          )}
        </div>
      </section>

      <section aria-labelledby={`${id}-holds`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-holds`} className="text-lg font-semibold text-ink">The hold shelf</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.data && (
            <HoldShelfForm
              orgId={orgId}
              days={settings.data.hold_pickup_days ?? 7}
              canManage={canManage}
            />
          )}
        </div>
      </section>

      <section aria-labelledby={`${id}-notices`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-notices`} className="text-lg font-semibold text-ink">Notices to patrons</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.data && (
            <NoticesForm
              orgId={orgId}
              saved={{
                notices_hold_ready: !!settings.data.notices_hold_ready,
                notices_due_soon_days: settings.data.notices_due_soon_days ?? null,
                notices_overdue_days: settings.data.notices_overdue_days ?? [],
                notices_lost: !!settings.data.notices_lost,
                notices_footer: settings.data.notices_footer ?? null,
              }}
              canManage={canManage}
            />
          )}
          <div className="pt-4 border-t border-lichen">
            <NoticeWording orgId={orgId} canManage={canManage} />
          </div>
        </div>
      </section>

      <section aria-labelledby={`${id}-fines`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-fines`} className="text-lg font-semibold text-ink">Fines</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.data && (
            <FinesForm
              orgId={orgId}
              saved={{ currency: settings.data.currency ?? 'USD', fines_limit: settings.data.fines_limit ?? null }}
              canManage={canManage}
            />
          )}
        </div>
      </section>

      <section aria-labelledby={`${id}-privacy`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-privacy`} className="text-lg font-semibold text-ink">Privacy</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.data && (
            <PrivacyForm
              orgId={orgId}
              saved={settings.data.anonymize_after_days === undefined ? 0 : settings.data.anonymize_after_days}
              canManage={canManage}
            />
          )}
          {settings.data && (
            <div className="pt-4 border-t border-lichen">
              <ReadsKeptForm
                orgId={orgId}
                saved={settings.data.patron_reads_kept_days === undefined ? 365 : settings.data.patron_reads_kept_days}
                canManage={canManage}
              />
            </div>
          )}
        </div>
      </section>

      <section aria-labelledby={`${id}-covers`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-covers`} className="text-lg font-semibold text-ink">Covers</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          <Covers orgId={orgId} canRun={hasPermission('library.edit')} />
        </div>
      </section>

      <section aria-labelledby={`${id}-connections`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-connections`} className="text-lg font-semibold text-ink">Connections</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          <Connections orgId={orgId} />
        </div>
      </section>
    </div>
  );
}
