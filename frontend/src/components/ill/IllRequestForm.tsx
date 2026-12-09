/**
 * IllRequestForm — ask for something on interlibrary loan: a title the search
 * found, or one typed in.
 *
 * The libraries found to have it are put in the order they are best asked
 * (services/ill_routing.py), which can be changed.
 */
import { useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ILL_FORMATS, type IllTitle } from '../../lib/api/ill';
import {
  illRequestKeys, placeIllRequest, routeIllRequest, type IllForWhom, type IllLenderIn, type IllRequest,
} from '../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { useMyIllLibraries } from '../../hooks/useMyIllLibraries';
import IllForWhomFields from './IllForWhomFields';
import IllLenderList, { type LenderChoice } from './IllLenderList';
import { Labelled } from './illUi';
import { button, fieldClass } from './illStyles';
import { forWhomFormOf, forWhomOf } from './illForWhom';
import { WHY_NOT } from './illRequestText';

const ONLINE = new Set(['ebook', 'eaudio', 'evideo', 'online']);
const NOBODY: IllLenderIn[] = [];

export default function IllRequestForm({ orgId, title, forWhom, onPlaced, onCancel }: {
  orgId: string;
  /** What the search found; none, and it's typed in. */
  title?: IllTitle;
  /** Who it's for, if that's known. */
  forWhom?: Partial<IllForWhom>;
  onPlaced: (request: IllRequest) => void;
  onCancel: () => void;
}) {
  const { libraries, mayActFor, directory, isLoading } = useMyIllLibraries(orgId);
  const borrowers = mayActFor.filter((l) => l.borrows);
  const [chosenBorrower, setBorrower] = useState('');
  const borrower = chosenBorrower || (libraries.filter((l) => l.borrows)[0] ?? borrowers[0])?.library_id || '';
  const [what, setWhat] = useState({ title: '', author: '', format: 'book', year: '', isbn: '' });
  const [whom, setWhom] = useState(forWhomFormOf(forWhom));
  // Until someone changes the order, it is the one worked out.
  const [order, setOrder] = useState<LenderChoice[] | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const format = title?.format ?? what.format;
  const found: IllLenderIn[] = title
    ? title.holdings.map((h) => ({ library_id: h.library_id, status: h.status, call_number: h.call_number, location: h.location }))
    : NOBODY;
  const route = useQuery({
    queryKey: illRequestKeys.route(orgId, borrower, format, found),
    queryFn: () => routeIllRequest(orgId, borrower, format, found),
    enabled: !!title && !!borrower,
    staleTime: Infinity,
  });
  // One outside the group isn't asked for what another wants.
  const outside = directory.some((l) => l.library_id === borrower && l.outside);
  const askable = directory.filter((l) => l.lends && l.library_id !== borrower && !(outside && l.outside));
  // No search finds what those outside it have.
  const beyond = askable.filter((l) => l.outside);
  const lenders = order ?? route.data?.lenders ?? [];
  const leftOut = (route.data?.left_out ?? []).filter((l) => l.why && !lenders.some((x) => x.library_id === l.library_id));

  const set = (key: keyof typeof what) => ({
    value: what[key], className: fieldClass,
    onChange: (e: { target: { value: string } }) => setWhat({ ...what, [key]: e.target.value }),
  });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    if (!title && !what.title.trim()) {
      setError('Give the title.');
      return;
    }
    if (!title && what.year.trim() && !/^\d{4}$/.test(what.year.trim())) {
      setError('Give the year as four digits, like 2024.');
      return;
    }
    setError('');
    setSaving(true);
    try {
      onPlaced(await placeIllRequest(orgId, {
        ...forWhomOf(whom),
        borrower_id: borrower,
        ...(title
          ? {
            title: (title.subtitle ? `${title.title}: ${title.subtitle}` : title.title).slice(0, 1000),
            author: title.author, format, publisher: title.publisher, year: title.year, edition: title.edition,
            isbns: title.isbns, oclc: title.oclc, lccn: title.lccn,
          }
          : {
            title: what.title.trim(), author: what.author.trim() || null, format,
            year: what.year.trim() ? Number(what.year) : null, isbns: what.isbn.trim() ? [what.isbn.trim()] : [],
          }),
        lenders: lenders.map((l) => ({ library_id: l.library_id, status: l.status, call_number: l.call_number, location: l.location })),
        // What was worked out may have changed a little; what someone chose hasn't.
        keep_order: order !== null || !title,
      }));
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setSaving(false);
    }
  };

  if (!isLoading && !borrowers.length) {
    return (
      <div className="space-y-2">
        <p className="text-sm text-ink">You aren’t on the staff of a library that borrows. Whoever runs interlibrary loan can add you to one.</p>
        <button type="button" onClick={onCancel} className={button.tertiary}>Close</button>
      </div>
    );
  }
  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-label={title ? `Request ${title.title}` : 'New request'} className="space-y-4">
      {borrowers.length > 1 && (
        <Labelled label="For which library">
          {(ids) => (
            <select {...ids} value={borrower} className={fieldClass} onChange={(e) => { setBorrower(e.target.value); if (title) setOrder(null); }}>
              {borrowers.map((l) => <option key={l.library_id} value={l.library_id}>{l.outside ? `${l.name} (outside the group)` : l.name}</option>)}
            </select>
          )}
        </Labelled>
      )}
      {!title && (
        <fieldset>
          <legend className="text-sm font-medium text-ink mb-1">What it is</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <Labelled label="Title" className="sm:col-span-2">{(ids) => <input {...ids} {...set('title')} maxLength={1000} required />}</Labelled>
            <Labelled label="Author">{(ids) => <input {...ids} {...set('author')} maxLength={500} />}</Labelled>
            <Labelled label="Format">
              {(ids) => (
                <select {...ids} {...set('format')}>
                  {Object.entries(ILL_FORMATS).filter(([k]) => !ONLINE.has(k)).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              )}
            </Labelled>
            <Labelled label="Year">{(ids) => <input {...ids} {...set('year')} inputMode="numeric" maxLength={4} />}</Labelled>
            <Labelled label="ISBN">{(ids) => <input {...ids} {...set('isbn')} maxLength={20} />}</Labelled>
          </div>
        </fieldset>
      )}
      <IllForWhomFields form={whom} onChange={setWhom} />
      {title && route.isLoading && <p className="text-sm text-archive">Working out which libraries to ask…</p>}
      {route.error && <p role="alert" className="text-sm text-semantic-error">{getFriendlyErrorMessage(route.error)}</p>}
      {(!title || route.data) && (
        <div>
          <IllLenderList label="Libraries to ask, in this order" chosen={lenders} onChange={setOrder}
            choices={!title ? askable : beyond.length ? beyond : undefined}
            addLabel={title ? 'Add a library outside the group' : undefined}
            empty={title ? 'No library that has it can be asked now. You can still place the request, and choose libraries later.' : 'None yet.'} />
          {leftOut.length > 0 && (
            <p className="text-xs text-archive mt-2">
              Not asked: {leftOut.map((l) => `${l.name} (${WHY_NOT[l.why!]})`).join(', ')}.
            </p>
          )}
        </div>
      )}
      {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={saving || undefined} className={button.primary}>{saving ? 'Placing…' : 'Place the request'}</button>
        <button type="button" onClick={onCancel} className={button.tertiary}>Cancel</button>
      </div>
    </form>
  );
}
