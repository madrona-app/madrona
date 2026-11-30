/**
 * Library > Settings.
 *
 * The library's MARC organization code (or ISIL). Exported MARC, and the
 * MARC harvesters collect from the public catalog, use it to name the
 * library: as the holder of each copy (852 $a, $5 on notes about copies), as
 * the owner of the record number (001, 003), and as the agency that made or
 * changed a record (040). Backend: routers/library_settings.py.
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
    </div>
  );
}
