/** IllSearchForm — what to look for in every library's catalog. */
import { useId, useState, type FormEvent } from 'react';
import { illQueryIsEmpty, type IllQuery } from '../../lib/api/ill';
import { Labelled } from './illUi';
import { button, fieldClass, linkClass } from './illStyles';

export default function IllSearchForm({ query, onSearch }: { query: IllQuery; onSearch: (q: IllQuery) => void }) {
  const id = useId();
  const [draft, setDraft] = useState(query);
  // Going back to an earlier search puts it in the form.
  const [from, setFrom] = useState(query);
  if (JSON.stringify(from) !== JSON.stringify(query)) {
    setFrom(query);
    setDraft(query);
  }
  const [more, setMore] = useState(!!(query.title || query.author || query.subject || query.isbn));
  const [error, setError] = useState('');
  const input = (key: keyof IllQuery) => ({
    value: draft[key],
    maxLength: key === 'isbn' ? 40 : 300,
    onChange: (e: { target: { value: string } }) => setDraft({ ...draft, [key]: e.target.value }),
    className: fieldClass,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (illQueryIsEmpty(draft)) {
      setError('Type something to look for.');
      return;
    }
    setError('');
    onSearch(draft);
  };
  return (
    <form role="search" aria-label="Libraries" onSubmit={submit} className="bg-parchment border border-lichen rounded-lg px-6 py-4 mb-4">
      <label htmlFor={`${id}-q`} className="block text-sm font-medium text-ink mb-1">Title, author, subject or ISBN</label>
      <div className="flex flex-wrap gap-2">
        <input id={`${id}-q`} type="search" {...input('q')} className={`${fieldClass} flex-1 min-w-[14rem]`}
          aria-describedby={error ? `${id}-error` : undefined} aria-invalid={error ? true : undefined} />
        <button type="submit" className={button.primary}>Search</button>
      </div>
      {error && <p id={`${id}-error`} role="alert" className="text-sm text-semantic-error mt-1">{error}</p>}
      <button type="button" aria-expanded={more} aria-controls={`${id}-more`} onClick={() => setMore(!more)}
        className={`mt-2 text-sm ${linkClass}`}>
        {more ? 'Fewer fields' : 'More fields'}
      </button>
      <div id={`${id}-more`} hidden={!more} className="mt-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="Title">{(ids) => <input {...ids} {...input('title')} />}</Labelled>
          <Labelled label="Author">{(ids) => <input {...ids} {...input('author')} />}</Labelled>
          <Labelled label="Subject">{(ids) => <input {...ids} {...input('subject')} />}</Labelled>
          <Labelled label="ISBN">{(ids) => <input {...ids} {...input('isbn')} />}</Labelled>
        </div>
      </div>
    </form>
  );
}
