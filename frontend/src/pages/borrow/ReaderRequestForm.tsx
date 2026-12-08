/**
 * ReaderRequestForm — a reader asks their library for something: a title the
 * search found, or one typed in. Signed in, who they are is known; else they
 * say, with their card's PIN if their library's system can check it.
 */
import { useRef, useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ILL_FORMATS, type IllTitle } from '../../lib/api/ill';
import {
  placeReaderRequest, readerKeys, readerMessage, type Reader, type ReaderLibrary, type ReaderPlaced,
} from '../../lib/api/illReaders';
import { Labelled } from '../../components/bridge/illUi';
import { button, fieldClass } from '../../components/bridge/illStyles';
import { todayHere } from '../../components/bridge/illForWhom';

const ONLINE = new Set(['ebook', 'eaudio', 'evideo', 'online']);

export default function ReaderRequestForm({ slug, libraries, library, onLibrary, reader, title, onPlaced, onCancel }: {
  slug: string;
  libraries: ReaderLibrary[];
  /** The reader's, if it's known. */
  library: ReaderLibrary | null;
  onLibrary: (id: string) => void;
  reader: Reader | null;
  /** What the search found; none, and it's typed in. */
  title?: IllTitle;
  onPlaced: (placed: ReaderPlaced) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState({
    title: '', author: '', format: 'book', year: '', isbn: '',
    name: '', card: '', pin: '', email: reader?.email ?? '', phone: reader?.phone ?? '', needed_by: '', note: '',
  });
  const [wrong, setWrong] = useState<{ field: string; message: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const ref = useRef<HTMLFormElement>(null);
  const queryClient = useQueryClient();
  type Key = keyof typeof form;
  const input = (key: Key, maxLength: number) => ({
    name: key, value: form[key], maxLength, className: fieldClass, 'aria-invalid': wrong?.field === key || undefined,
    onChange: (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value })),
  });
  const signedIn = !!reader && reader.library_id === library?.library_id;
  // Chosen above, it isn't asked again.
  const [asksLibrary] = useState(!library);

  const refuse = (field: string, message: string) => {
    setWrong({ field, message });
    (ref.current?.elements.namedItem(field) as HTMLElement | null)?.focus?.();
  };
  const problem = (): [string, string] | null => {
    const has = (key: Key) => !!form[key].trim();
    if (!title && !has('title')) return ['title', 'Give the title.'];
    if (!title && has('year') && !/^\d{4}$/.test(form.year.trim())) return ['year', 'Give the year as four digits, like 2024.'];
    if (!library) return ['library', 'Choose your library.'];
    if (!signedIn && !has('name')) return ['name', 'Give your name.'];
    if (!signedIn && !has('card')) return ['card', 'Give your library card number.'];
    if (!signedIn && library.checks_cards && !has('pin')) return ['pin', 'Give your library card’s PIN or password.'];
    if (has('email') && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email.trim())) return ['email', 'Give your whole email address.'];
    if (!has('email') && !has('phone') && !(signedIn && (reader.email || reader.phone))) {
      return ['email', 'Give an email address or phone number, so that you can be told when it comes.'];
    }
    if (has('needed_by') && form.needed_by < todayHere()) return ['needed_by', 'The day you need it by has passed.'];
    return null;
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    const found = problem();
    if (found) {
      refuse(...found);
      return;
    }
    setWrong(null);
    setSaving(true);
    const or = (key: Key) => form[key].trim() || null;
    try {
      onPlaced(await placeReaderRequest(slug, {
        library_id: library!.library_id,
        ...(title
          ? {
            title: (title.subtitle ? `${title.title}: ${title.subtitle}` : title.title).slice(0, 1000),
            author: title.author, format: title.format, publisher: title.publisher, year: title.year,
            edition: title.edition, isbns: title.isbns, oclc: title.oclc, lccn: title.lccn,
            lenders: title.holdings.map((h) => ({ library_id: h.library_id, status: h.status, call_number: h.call_number, location: h.location })),
          }
          : {
            title: form.title.trim(), author: or('author'), format: form.format, year: or('year') ? Number(form.year) : null,
            isbns: or('isbn') ? [form.isbn.trim()] : [], lenders: [],
          }),
        ...(!signedIn && { name: or('name'), card: or('card'), pin: library!.checks_cards ? form.pin : null }),
        email: or('email'), phone: or('phone'), needed_by: or('needed_by'), note: or('note'),
      }));
    } catch (err) {
      setForm((f) => ({ ...f, pin: '' }));
      setWrong({ field: '', message: readerMessage(err) });
      setSaving(false);
      // They may have been signed out since; then they're asked who they are.
      if (signedIn) void queryClient.invalidateQueries({ queryKey: readerKeys.session(slug) });
    }
  };

  return (
    <form ref={ref} onSubmit={(e) => void submit(e)} noValidate aria-label={title ? `Ask for ${title.title}` : 'Ask for something else'}
      className="space-y-4">
      {!title && (
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-1">What you’d like</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <Labelled label="Title" className="sm:col-span-2">{(ids) => <input {...ids} {...input('title', 1000)} required />}</Labelled>
            <Labelled label="Author">{(ids) => <input {...ids} {...input('author', 500)} />}</Labelled>
            <Labelled label="Format">
              {(ids) => (
                <select {...ids} name="format" value={form.format} className={fieldClass}
                  onChange={(e) => setForm({ ...form, format: e.target.value })}>
                  {Object.entries(ILL_FORMATS).filter(([k]) => !ONLINE.has(k)).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              )}
            </Labelled>
            <Labelled label="Year (if it matters)">{(ids) => <input {...ids} {...input('year', 4)} inputMode="numeric" />}</Labelled>
            <Labelled label="ISBN (if you have it)">{(ids) => <input {...ids} {...input('isbn', 20)} />}</Labelled>
          </div>
        </fieldset>
      )}
      <fieldset>
        <legend className="text-sm font-medium text-ink mb-1">Who it’s for</legend>
        {signedIn ? (
          <p className="text-sm text-ink mb-2">{reader.name ?? `Card ${reader.card}`}, {reader.library}</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 mb-3">
            {asksLibrary || !library ? (
              <Labelled label="Your library" className="sm:col-span-2">
                {(ids) => (
                  <select {...ids} name="library" value={library?.library_id ?? ''} className={fieldClass}
                    aria-invalid={wrong?.field === 'library' || undefined} onChange={(e) => onLibrary(e.target.value)}>
                    <option value="">Choose your library</option>
                    {libraries.filter((l) => l.requests).map((l) => <option key={l.library_id} value={l.library_id}>{l.name}</option>)}
                  </select>
                )}
              </Labelled>
            ) : <p className="sm:col-span-2 text-sm text-ink">{library.name}</p>}
            <Labelled label="Your name">{(ids) => <input {...ids} {...input('name', 200)} autoComplete="name" required />}</Labelled>
            <Labelled label="Library card number">{(ids) => <input {...ids} {...input('card', 80)} autoComplete="off" required />}</Labelled>
            {library?.checks_cards && (
              <Labelled label="PIN or password" hint="The one you use with your library card.">
                {(ids) => <input {...ids} {...input('pin', 80)} type="password" autoComplete="off" required />}
              </Labelled>
            )}
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="Email" hint="To tell you when it comes.">
            {(ids) => <input {...ids} {...input('email', 255)} type="email" autoComplete="email" />}
          </Labelled>
          <Labelled label="Phone">{(ids) => <input {...ids} {...input('phone', 50)} type="tel" autoComplete="tel" />}</Labelled>
        </div>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2">
        <Labelled label="Needed by (if it matters)">
          {(ids) => <input {...ids} {...input('needed_by', 10)} type="date" min={todayHere()} />}
        </Labelled>
        <Labelled label="Note for your library">{(ids) => <textarea {...ids} {...input('note', 1000)} rows={2} />}</Labelled>
      </div>
      {wrong && <p role="alert" className="text-sm text-semantic-error">{wrong.message}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={saving || undefined} className={button.primary}>{saving ? 'Asking…' : 'Ask for it'}</button>
        <button type="button" onClick={onCancel} className={button.tertiary}>Cancel</button>
      </div>
    </form>
  );
}
