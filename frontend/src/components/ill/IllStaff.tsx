/** IllStaff — who works for a library, and so acts for it in interlibrary loan. */
import { useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getIllPeople, illKeys, setIllStaff, type IllLibrary, type IllStaffMember } from '../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../lib/focusWhenLost';
import { Labelled, Section, Tick } from './illUi';
import { button, fieldClass, linkClass } from './illStyles';

export default function IllStaff({ orgId, library, onChanged }: {
  orgId: string;
  library: IllLibrary;
  onChanged: (saved: IllLibrary) => void;
}) {
  const [adding, setAdding] = useState(false);
  const [q, setQ] = useState('');
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const addRef = useRef<HTMLButtonElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  useFocusWhenLost(`${adding} ${library.staff.length}`, () => (adding ? firstField(boxRef.current) : addRef.current));
  const looking = q.trim().length >= 2;
  const people = useQuery({
    queryKey: illKeys.people(orgId, q.trim()),
    queryFn: () => getIllPeople(orgId, q.trim()),
    enabled: adding && looking,
  });
  const found = (people.data?.items ?? []).filter((p) => !library.staff.some((s) => s.user_id === p.user_id));
  const can = library.may_manage;

  const save = async (staff: Pick<IllStaffMember, 'user_id' | 'is_manager'>[], said: string) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      onChanged(await setIllStaff(orgId, library.library_id, staff.map(({ user_id, is_manager }) => ({ user_id, is_manager }))));
      setStatus(said);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    }
    setBusy(false);
  };

  return (
    <Section title="Staff" intro="They ask for and lend books for this library. Its managers also change its entry."
      action={can && !adding && (
        <button ref={addRef} type="button" className={button.secondary} onClick={() => { setQ(''); setStatus(''); setAdding(true); }}>
          Add someone
        </button>
      )}>
      <p role="status" className="sr-only">{status}</p>
      {error && <p role="alert" className="text-sm text-semantic-error mb-2">{error}</p>}
      {adding && (
        <div ref={boxRef} className="border border-lichen rounded-lg p-4 mb-3 space-y-3">
          <Labelled label="Name or email" hint="People already in your organization.">
            {(ids) => <input {...ids} type="search" value={q} maxLength={200} className={fieldClass} onChange={(e) => setQ(e.target.value)} />}
          </Labelled>
          {looking && people.isSuccess && found.length === 0 && <p role="status" className="text-sm text-ink">No one else by that name.</p>}
          {looking && found.length > 0 && (
            <ul aria-label="People found" className="divide-y divide-lichen">
              {found.slice(0, 10).map((p) => (
                <li key={p.user_id} className="py-1 flex flex-wrap items-center justify-between gap-3 text-sm text-ink">
                  <span>{p.name}{p.name !== p.email && <span className="text-archive"> {p.email}</span>}</span>
                  <button type="button" className={button.tertiary} aria-label={`Add ${p.name}`}
                    onClick={() => void save([...library.staff, { user_id: p.user_id, is_manager: false }], `${p.name} added`)}>
                    Add
                  </button>
                </li>
              ))}
            </ul>
          )}
          <button type="button" className={button.secondary} onClick={() => setAdding(false)}>Done</button>
        </div>
      )}
      {library.staff.length === 0 && <p className="text-sm text-ink">No one yet.</p>}
      {library.staff.length > 0 && (
        <ul aria-label="Staff" className="divide-y divide-lichen">
          {library.staff.map((s) => (
            <li key={s.user_id} className="py-2 flex flex-wrap items-center justify-between gap-3 text-sm text-ink">
              <span>{s.name}{s.name !== s.email && <span className="text-archive"> {s.email}</span>}</span>
              {can ? (
                <span className="flex items-center gap-4">
                  <Tick label="Manager" checked={s.is_manager}
                    onChange={(on) => void save(
                      library.staff.map((x) => (x.user_id === s.user_id ? { ...x, is_manager: on } : x)), `${s.name} changed`)} />
                  <button type="button" className={linkClass} aria-label={`Remove ${s.name}`}
                    onClick={() => void save(library.staff.filter((x) => x.user_id !== s.user_id), `${s.name} removed`)}>
                    Remove
                  </button>
                </span>
              ) : s.is_manager && <span className="text-archive">Manager</span>}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
