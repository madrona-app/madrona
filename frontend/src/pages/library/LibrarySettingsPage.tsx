/**
 * Library > Settings.
 *
 * The library's MARC organization code (or ISIL). Exported MARC, and the
 * MARC harvesters collect from the public catalog, use it to name the
 * library: as the holder of each copy (852 $a, $5 on notes about copies), as
 * the owner of the record number (001, 003), and as the agency that made or
 * changed a record (040).
 *
 * Requests from the public catalog: whether registered patrons may sign in to
 * it with an emailed link and request copies for the reading room, and what
 * they are told when they do.
 *
 * The hold shelf: how many days the library is open that a copy put aside
 * for a hold waits to be collected. Backend: routers/library_settings.py.
 */
import { useId, useRef, useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Settings } from 'lucide-react';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  getLibrarySettings,
  librarySettingsQueryKey,
  MARC_ORG_CODE_HINT,
  MARC_ORG_CODE_PATTERN,
  updateLibrarySettings,
} from '../../lib/api/library';
import { usePermissions } from '../../hooks/usePermissions';
import { MadronaLoader } from '../../components/ui/MadronaLoader';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const fieldClass =
  'w-full max-w-xs px-3 py-2 border border-lichen rounded-lg bg-parchment text-ink font-mono focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2 focus-visible:border-bark';
const linkClass = `text-bark hover:text-copper-dark underline underline-offset-2 rounded ${focusRing}`;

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
            Changing this requires permission to manage organization settings.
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

/** Requests from the public catalog. Mounted once the settings have loaded. */
function RequestsForm({ orgId, enabled, note, canManage }: {
  orgId: string;
  enabled: boolean;
  note: string;
  canManage: boolean;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [on, setOn] = useState(enabled);
  const [draft, setDraft] = useState(note);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const mutation = useMutation({
    mutationFn: () => updateLibrarySettings(orgId, {
      catalog_requests_enabled: on, catalog_requests_note: draft.trim() || null,
    }),
    onSuccess: (next) => {
      queryClient.setQueryData(librarySettingsQueryKey(orgId), next);
      setDraft(next.catalog_requests_note ?? '');
      setError('');
      setStatus(next.catalog_requests_enabled
        ? 'Saved. Registered patrons can request items from the public catalog.'
        : 'Saved. The public catalog does not take requests.');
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
            their patron record (there is no password), then request copies to use in the reading room. Their
            requests reach the reading-room desk like any other, marked as requested online.
          </p>
          <p>
            Only patrons whose registration is current and who aren&apos;t blocked can request, and only copies on
            the shelf that the public catalog shows. The public catalog itself is turned on in the Discover settings.
          </p>
        </div>
        <div className="flex items-start gap-2">
          <input
            id={`${id}-on`}
            type="checkbox"
            checked={on}
            onChange={(e) => setOn(e.target.checked)}
            disabled={!canManage}
            className="mt-1"
          />
          <label htmlFor={`${id}-on`} className="text-sm font-medium text-ink">
            Registered patrons can request items from the public catalog
          </label>
        </div>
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
            {mutation.isPending ? 'Saving…' : 'Save request settings'}
          </button>
        ) : (
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage organization settings.</p>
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
          <p className="text-sm text-accessible-gray">Changing this requires permission to manage organization settings.</p>
        )}
      </form>
      <div role="status" aria-live="polite" className="text-sm text-semantic-success min-h-[1.25rem]">
        {status}
      </div>
    </>
  );
}

export default function LibrarySettingsPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const id = useId();
  const { hasPermission } = usePermissions();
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
              canManage={hasPermission('org.manage_settings')}
            />
          )}
        </div>
      </section>

      <section aria-labelledby={`${id}-requests`} className="bg-parchment rounded-lg border border-lichen shadow-sm">
        <div className="px-6 py-4 border-b border-lichen">
          <h2 id={`${id}-requests`} className="text-lg font-semibold text-ink">Requests from the public catalog</h2>
        </div>
        <div className="px-6 py-5 space-y-3">
          {settings.data && (
            <RequestsForm
              orgId={orgId}
              enabled={settings.data.catalog_requests_enabled}
              note={settings.data.catalog_requests_note ?? ''}
              canManage={hasPermission('org.manage_settings')}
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
              canManage={hasPermission('org.manage_settings')}
            />
          )}
        </div>
      </section>
    </div>
  );
}
