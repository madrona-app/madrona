/**
 * IllLibraryForm — add a library to the interlibrary loan directory, or
 * change its entry. Those who run interlibrary loan change all of it; a
 * library's own manager, what is the library's to say.
 */
import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  addIllLibrary, getIllConnections, getIllSystems, ILL_FORMATS, ILL_KIND_LABELS, ILL_NOTIFY_LABELS, ILL_READER_LABELS, illKeys, updateIllLibrary,
  type IllLibrary, type IllLibraryKind, type IllNotify,
} from '../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { Labelled, Tick } from './illUi';
import { button, fieldClass, linkClass } from './illStyles';
import { ILL_SYSTEM_KINDS } from './illSystems';
import { DAYS, LIBRARY_NUMBERS, libraryFieldsOf, libraryFormOf, libraryProblem, type LibraryForm } from './illEntry';

const legend = 'text-base font-medium text-ink mb-2';

export default function IllLibraryForm({ orgId, library, everything, onSaved, onCancel }: {
  orgId: string;
  /** The library being changed; none, a new one. */
  library?: IllLibrary;
  /** Whether whoever this is runs interlibrary loan. */
  everything: boolean;
  onSaved: (saved: IllLibrary) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<LibraryForm>(() => libraryFormOf(library));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const { data: connections } = useQuery({
    queryKey: illKeys.connections(orgId),
    queryFn: () => getIllConnections(orgId),
    enabled: everything,
  });
  const { data: systems } = useQuery({
    queryKey: illKeys.systems(orgId),
    queryFn: () => getIllSystems(orgId),
    enabled: everything && form.outside,
  });
  const set = (change: Partial<LibraryForm>) => setForm((f) => ({ ...f, ...change }));
  type TextKey = {
    [K in keyof LibraryForm]: string extends LibraryForm[K] ? K : never
  }[keyof LibraryForm];
  const text = (key: TextKey, maxLength = 200) => ({
    value: form[key], maxLength, className: fieldClass,
    onChange: (e: { target: { value: string } }) => set({ [key]: e.target.value } as Partial<LibraryForm>),
  });

  const number = (key: keyof typeof LIBRARY_NUMBERS) => (
    <Labelled label={LIBRARY_NUMBERS[key].label} hint={LIBRARY_NUMBERS[key].hint}>
      {(ids) => <input {...ids} inputMode="numeric" {...text(key, 3)} />}
    </Labelled>
  );

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    const problem = libraryProblem(form);
    setError(problem);
    if (problem) return;
    setSaving(true);
    try {
      const fields = libraryFieldsOf(form, everything);
      onSaved(library ? await updateIllLibrary(orgId, library.library_id, fields) : await addIllLibrary(orgId, fields));
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void save(e)} noValidate aria-label={library ? library.name : 'New library'}
      className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4 space-y-6">
      {everything && (
        <fieldset>
          <legend className={legend}>The library</legend>
          <div className="grid gap-3 sm:grid-cols-[2fr_1fr_1fr]">
            <Labelled label="Name">{(ids) => <input {...ids} {...text('name')} />}</Labelled>
            <Labelled label="Code" hint="Short, like MAPLE.">{(ids) => <input {...ids} {...text('code', 20)} />}</Labelled>
            <Labelled label="Kind">
              {(ids) => (
                <select {...ids} value={form.kind} className={fieldClass} onChange={(e) => set({ kind: e.target.value as IllLibraryKind })}>
                  {Object.entries(ILL_KIND_LABELS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              )}
            </Labelled>
          </div>
          <div className="my-3">
            <Tick label="Outside the group" hint="Loans are passed to and from it. It isn’t searched or emailed, and is asked after those in the group."
              checked={form.outside} onChange={(outside) => set({ outside })} />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            {form.outside ? (
              <Labelled className="sm:col-span-2" label="Reached through" hint={(
                <>The system loans are passed to. <Link className={linkClass} to={`/organizations/${orgId}/bridge/setup/connectors/new/ill-system`}>Connect an interlibrary loan system</Link></>
              )}>
                {(ids) => (
                  <select {...ids} value={form.system_id} className={fieldClass} onChange={(e) => set({ system_id: e.target.value })}>
                    <option value="">Nothing: it’s asked by hand</option>
                    {(systems?.items ?? []).map((s) => (
                      <option key={s.connector_instance_id} value={s.connector_instance_id}>
                        {s.name} ({ILL_SYSTEM_KINDS[s.kind].label}{s.is_active ? '' : ', turned off'})
                      </option>
                    ))}
                    {library?.system_id && !systems && <option value={library.system_id}>{library.system_name}</option>}
                  </select>
                )}
              </Labelled>
            ) : (<>
            <Labelled className="sm:col-span-1" label="Catalog" hint={(
              <>Which connection it is searched through. <Link className={linkClass} to={`/organizations/${orgId}/bridge/setup/connectors/new/library-system`}>Connect a library system</Link></>
            )}>
              {(ids) => (
                <select {...ids} value={form.connector_instance_id} className={fieldClass}
                  onChange={(e) => set({ connector_instance_id: e.target.value })}>
                  <option value="">Not searched</option>
                  {(connections?.items ?? []).map((c) => (
                    <option key={c.connector_instance_id} value={c.connector_instance_id}>
                      {c.name} ({c.system_label}{c.is_active ? '' : ', turned off'})
                    </option>
                  ))}
                  {library?.connector_instance_id && !connections && (
                    <option value={library.connector_instance_id}>{library.connection_name}</option>
                  )}
                </select>
              )}
            </Labelled>
            <Labelled className="sm:col-span-2" label="Codes on its copies"
              hint="If it shares its catalog: the codes the system marks this library’s copies with, with commas between them.">
              {(ids) => <input {...ids} {...text('branch_codes', 2000)} />}
            </Labelled>
            </>)}
            <Labelled label="Symbol" hint="What other systems know it by, like ISIL:US-MB.">
              {(ids) => <input {...ids} {...text('symbol', 100)} />}
            </Labelled>
          </div>
          <div className="mt-3">
            <Tick label={form.outside ? 'In use' : 'In the group'} hint={form.outside ? 'One that isn’t is kept, but not asked.' : 'One that isn’t is kept, but neither searched nor asked.'} checked={form.is_active}
              onChange={(is_active) => set({ is_active })} />
          </div>
        </fieldset>
      )}
      <fieldset>
        <legend className={legend}>Who to ask for</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="Name">{(ids) => <input {...ids} {...text('contact_name')} />}</Labelled>
          <Labelled label="Email">{(ids) => <input {...ids} type="email" {...text('email', 255)} />}</Labelled>
          <Labelled label="Phone">{(ids) => <input {...ids} type="tel" {...text('phone', 50)} />}</Labelled>
          <Labelled label="Website">{(ids) => <input {...ids} type="url" {...text('website', 500)} />}</Labelled>
          {!form.outside && (
            <Labelled label="Email it about its requests" hint="At the address above.">
              {(ids) => (
                <select {...ids} value={form.notify} className={fieldClass} onChange={(e) => set({ notify: e.target.value as IllNotify })}>
                  {Object.entries(ILL_NOTIFY_LABELS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              )}
            </Labelled>
          )}
        </div>
      </fieldset>
      <fieldset>
        <legend className={legend}>Where books are sent</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="Street">{(ids) => <input {...ids} {...text('street', 300)} />}</Labelled>
          <Labelled label="Town or city">{(ids) => <input {...ids} {...text('city', 120)} />}</Labelled>
          <Labelled label="State">{(ids) => <input {...ids} {...text('state', 60)} />}</Labelled>
          <Labelled label="Postal code">{(ids) => <input {...ids} {...text('postal_code', 20)} />}</Labelled>
          <Labelled label="Courier stop">{(ids) => <input {...ids} {...text('courier_stop', 60)} />}</Labelled>
          <Labelled label="Note for deliveries">{(ids) => <input {...ids} {...text('delivery_note', 500)} />}</Labelled>
        </div>
      </fieldset>
      <fieldset>
        <legend className={legend}>Hours</legend>
        <div className="grid gap-3 grid-cols-2 sm:grid-cols-4">
          {DAYS.map(([day, label]) => (
            <Labelled key={day} label={label}>
              {(ids) => (
                <input {...ids} maxLength={60} value={form.hours[day] ?? ''} className={fieldClass}
                  onChange={(e) => set({ hours: { ...form.hours, [day]: e.target.value } })} />
              )}
            </Labelled>
          ))}
        </div>
        <p className="text-xs text-archive mt-1">Like 9–5. A day left empty is one it’s closed; with none given, it’s taken to be open on weekdays.</p>
      </fieldset>
      <fieldset>
        <legend className={legend}>Lending and borrowing</legend>
        <div className="space-y-2 mb-3">
          <Tick label="Lends to the others" checked={form.lends} onChange={(lends) => set({ lends })} />
          <Tick label="Borrows from the others" checked={form.borrows} onChange={(borrows) => set({ borrows })} />
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {number('loan_days')}
          {number('max_renewals')}
          {number('renewal_days')}
          {number('lend_at_once')}
        </div>
        <p className="text-xs text-archive mt-1 mb-3">Left empty, its loans are as the group’s settings say.</p>
        <Labelled label="Lending policy" hint="What the others should know before they ask.">
          {(ids) => <textarea {...ids} rows={3} {...text('lending_policy', 10000)} />}
        </Labelled>
        <fieldset className="mt-3">
          <legend className="text-sm font-medium text-ink mb-1">What it doesn’t lend</legend>
          <div className="grid gap-2 grid-cols-2 sm:grid-cols-4">
            {Object.entries(ILL_FORMATS).map(([key, label]) => (
              <Tick key={key} label={label} checked={form.formats_not_lent.includes(key)}
                onChange={(on) => set({
                  formats_not_lent: on ? [...form.formats_not_lent, key] : form.formats_not_lent.filter((f) => f !== key),
                })} />
            ))}
          </div>
        </fieldset>
      </fieldset>
      {!form.outside && <fieldset>
        <legend className={legend}>Its readers</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="May they ask for things themselves?" hint={library && !library.checks_cards
            ? 'Its library system doesn’t check their cards, so staff look at each first whatever is chosen.'
            : 'On the group’s pages for readers, if it has them.'}>
            {(ids) => (
              <select {...ids} value={form.reader_requests} className={fieldClass}
                onChange={(e) => set({ reader_requests: e.target.value as LibraryForm['reader_requests'] })}>
                <option value="">As the group does</option>
                {Object.entries(ILL_READER_LABELS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Labelled>
          <Labelled label="Are they emailed about what they asked for?">
            {(ids) => (
              <select {...ids} value={form.email_readers} className={fieldClass}
                onChange={(e) => set({ email_readers: e.target.value as LibraryForm['email_readers'] })}>
                <option value="">As the group does</option>
                <option value="yes">Yes</option>
                <option value="no">No</option>
              </select>
            )}
          </Labelled>
          {number('reader_limit')}
        </div>
      </fieldset>}
      {everything && (
        <Labelled label="Note" hint="Seen only by those who run interlibrary loan.">
          {(ids) => <textarea {...ids} rows={2} {...text('admin_note', 10000)} />}
        </Labelled>
      )}
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={saving || undefined} className={button.primary}>{saving ? 'Saving…' : 'Save'}</button>
        <button type="button" onClick={onCancel} className={button.tertiary}>Cancel</button>
      </div>
    </form>
  );
}
