/**
 * DeskCheckOut — lend at the loan desk with a scanner: the patron's card,
 * then each copy. A scanner types what it reads and presses Enter, so there
 * is one field, focused and empty for the next scan, and what came of each
 * scan is listed under it. Scans are seen to one after another: a copy
 * scanned before its patron's card has been looked up waits for it.
 *
 * Scanning a card finds its patron: who they are, how they stand, and why
 * they can't borrow if they can't. Without a card, staff who may see patrons
 * find one by name. Scanning another card, where a copy is expected, goes on
 * to that patron. A barcode no copy has may be added quickly (FastAdd).
 */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../../../lib/apiClient';
import {
  checkOutLibraryLoan,
  findLibraryPatronByCard,
  getLibraryPatrons,
  libraryDeskPatronKey,
  NO_SUCH_COPY,
  type LibraryDeskPatron,
  type LibraryFastAdded,
  type LibraryPatronSummary,
} from '../../../lib/api/library';
import { firstField } from '../../../lib/focusWhenLost';
import FastAdd from '../FastAdd';
import { button, fieldClass, focusRing, linkClass } from '../libraryStyles';
import DeskLog from './DeskLog';
import PatronStanding from './PatronStanding';
import { lentOutcome, patronFacts, patronLine } from './deskText';
import { NoSuchCopy, useDeskLog, type DeskEntry } from './useDeskLog';
import { useDeskPatron } from './useDeskPatron';

const CHOICES = 8;

interface Props {
  orgId: string;
  /** Whom to lend to, once they're found. */
  patronId: string | null;
  onPatron: (patronId: string | null) => void;
  /** A copy was lent. */
  onLent: () => void;
  canFastAdd: boolean;
  canSeePatrons: boolean;
}

/** Patrons with a name like what was typed. */
interface Choices {
  of: string;
  patrons: LibraryPatronSummary[];
  total: number;
}

export default function DeskCheckOut({ orgId, patronId, onPatron, onLent, canFastAdd, canSeePatrons }: Props) {
  const uid = useId();
  const queryClient = useQueryClient();
  const [text, setText] = useState('');
  const [notFound, setNotFound] = useState('');
  const [choices, setChoices] = useState<Choices | null>(null);
  const [adding, setAdding] = useState<DeskEntry | null>(null);
  const { entries, scan, remove, forget, working } = useDeskLog();
  const fieldRef = useRef<HTMLInputElement>(null);
  const addRef = useRef<HTMLDivElement>(null);
  // Whom the next scan is for. Known as soon as a card is looked up, so that
  // a copy scanned right after it isn't lent to the patron before.
  const whoRef = useRef(patronId);
  useEffect(() => { whoRef.current = patronId; }, [patronId]);
  useEffect(() => { fieldRef.current?.focus(); }, []);
  useEffect(() => { if (adding) firstField(addRef.current)?.focus(); }, [adding]);

  // A patron's loans aren't left on the screen for the next one to see.
  const [shownFor, setShownFor] = useState(patronId);
  if (shownFor !== patronId) {
    setShownFor(patronId);
    setAdding(null);
    setNotFound('');
    setChoices(null);
    forget(patronId);
  }

  const { data: patron, error } = useDeskPatron(orgId, patronId);
  // Said once, as they're found; not again with each copy lent.
  const [greeted, setGreeted] = useState({ id: '', text: '' });
  if (patron && greeted.id !== patron.patron_id) setGreeted({ id: patron.patron_id, text: greeting(patron) });

  const goTo = (id: string | null) => {
    whoRef.current = id;
    onPatron(id);
  };
  const goToCard = (found: LibraryDeskPatron) => {
    queryClient.setQueryData(libraryDeskPatronKey(orgId, found.patron_id), found);
    goTo(found.patron_id);
  };

  /** Find whose card it is; or patrons of that name. */
  const find = async (wanted: string) => {
    setNotFound('');
    setChoices(null);
    try {
      goToCard(await findLibraryPatronByCard(orgId, wanted));
    } catch (err) {
      if (!canSeePatrons || !(err instanceof ApiError) || err.status !== 404) {
        setNotFound(`${wanted}: ${(err as Error).message}`);
        return;
      }
      const named = await getLibraryPatrons(orgId, { q: wanted, limit: CHOICES }).catch(() => null);
      if (named?.items.length) setChoices({ of: wanted, patrons: named.items, total: named.total });
      else setNotFound(`No patron has the card number or name “${wanted}”.`);
    }
  };

  /** Lend it to them; or if it's a card, go on to its patron. */
  const lend = async (code: string, to: string) => {
    try {
      const loan = await checkOutLibraryLoan(orgId, { patron_id: to, barcode: code });
      onLent();
      return lentOutcome(loan);
    } catch (err) {
      const { message } = err as Error;
      if (!message.includes(NO_SUCH_COPY)) throw err;
      const other = await findLibraryPatronByCard(orgId, code).catch(() => null);
      if (!other) throw new NoSuchCopy(message);
      if (other.patron_id !== to) goToCard(other);
      return null;
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const code = text.trim();
    fieldRef.current?.focus();
    if (!code) return;
    setText('');
    scan(code, async () => {
      const to = whoRef.current;
      if (to) return lend(code, to);
      await find(code);
      return null;
    }, () => whoRef.current);
  };

  // Added at the desk: lend it now. If the loan is refused (the patron is
  // blocked, say), the copy stays added and the desk says why.
  const added = (copy: LibraryFastAdded) => {
    if (adding) remove(adding.id);
    setAdding(null);
    fieldRef.current?.focus();
    scan(copy.barcode, async () => {
      try {
        return lentOutcome(await checkOutLibraryLoan(orgId, { patron_id: patronId!, barcode: copy.barcode }));
      } catch (err) {
        throw new Error(`Added, but not lent: ${(err as Error).message}`);
      } finally {
        onLent();
      }
    }, () => patronId);
  };

  const base = `/organizations/${orgId}/library`;
  const name = patron?.display_name;
  return (
    <section aria-labelledby={`${uid}-title`} className="bg-parchment border border-lichen rounded-lg px-6 py-4">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="min-w-0">
          <h2 id={`${uid}-title`} className="text-lg font-medium text-ink break-words">
            Check out{name ? <> to {canSeePatrons ? <Link to={`${base}/patrons/${patronId}`} className={linkClass}>{name}</Link> : name}</> : ''}
          </h2>
          {patron && <p className="text-sm text-archive">{patronLine(patron)}</p>}
        </div>
        {patronId && (
          <button
            type="button"
            aria-disabled={working || undefined}
            className={`${button.secondary} shrink-0`}
            onClick={() => {
              if (working) return;
              goTo(null);
              fieldRef.current?.focus();
            }}
          >
            Next patron
          </button>
        )}
      </div>
      <p role="status" className="sr-only">{patronId ? greeted.id === patronId && greeted.text : choices && choicesText(choices)}</p>
      {patronId && error && !patron && (
        <p role="alert" className="mb-3 text-sm text-semantic-error">Could not load the patron: {(error as Error).message}</p>
      )}
      {patron && <PatronStanding patron={patron} />}
      {/* The same field throughout, so that what is being scanned as the
          patron is found isn't lost. */}
      <form onSubmit={submit} noValidate aria-labelledby={`${uid}-title`} className={patron ? 'mt-4' : undefined}>
        <label htmlFor={`${uid}-scan`} className="block text-sm font-medium text-ink mb-1">{patronId ? 'Copy’s barcode' : 'Patron’s card'}</label>
        <div className="flex flex-wrap gap-2">
          <input
            id={`${uid}-scan`} ref={fieldRef} value={text} onChange={(e) => setText(e.target.value)} maxLength={100} autoComplete="off"
            aria-describedby={`${uid}-hint`} aria-invalid={(!patronId && !!notFound) || undefined} className={`${fieldClass} flex-1 basis-40`}
          />
          <button type="submit" className={button.primary}>{patronId ? 'Check out' : working ? 'Looking…' : 'Find'}</button>
        </div>
        <p id={`${uid}-hint`} className="text-sm text-archive mt-1">
          {patronId ? 'Scan each copy. Scan another card to go on to the next patron.'
            : canSeePatrons ? 'Scan it, or type its number or the patron’s name.' : 'Scan it, or type its number.'}
        </p>
      </form>
      {!patronId && notFound && (
        <p role="alert" className="mt-3 p-3 rounded-lg bg-semantic-error/10 border border-semantic-error/40 text-sm text-semantic-error">{notFound}</p>
      )}
      {!patronId && choices && (
        <Which choices={choices} onChoose={(id) => {
          goTo(id);
          fieldRef.current?.focus();
        }} />
      )}
      {patronId && (
        <DeskLog
          label="Just checked out"
          entries={entries}
          base={base}
          action={(e) => e.unknown && canFastAdd && adding?.id !== e.id && (
            <button type="button" onClick={() => setAdding(e)} className={`${button.secondary} mt-2`}>Add {e.code} quickly</button>
          )}
        />
      )}
      {patronId && adding && (
        <div ref={addRef}>
          <FastAdd key={adding.id} orgId={orgId} barcode={adding.code} onAdded={added}
            onCancel={() => { setAdding(null); fieldRef.current?.focus(); }} />
        </div>
      )}
    </section>
  );
}

const choicesText = ({ of, total }: Choices) => `${total} ${total === 1 ? 'patron' : 'patrons'} found for “${of}”.`;

/** Who they are and how they stand, for screen readers: the focus stays on the field. */
const greeting = (p: LibraryDeskPatron) =>
  `${[p.display_name, ...patronFacts(p).map((f) => f.text)].join(', ')}. ${p.cannot_borrow ?? 'Scan their copies.'}`;

/** Patrons to choose from, by name. */
function Which({ choices, onChoose }: { choices: Choices; onChoose: (patronId: string) => void }) {
  const uid = useId();
  return (
    <div className="mt-4">
      <h3 id={`${uid}-which`} className="text-sm font-medium text-ink mb-2">Which patron?</h3>
      <ul aria-labelledby={`${uid}-which`} className="border border-lichen rounded-lg divide-y divide-lichen">
        {choices.patrons.map((p) => (
          <li key={p.patron_id}>
            <button type="button" onClick={() => onChoose(p.patron_id)}
              className={`w-full min-h-[44px] px-3 py-2 text-left hover:bg-stone/40 rounded-lg ${focusRing}`}>
              <span className="block font-medium text-copper-dark">{p.display_name}</span>
              <span className="block text-sm text-archive">
                {[p.card_number ? `Card ${p.card_number}` : 'No card', p.category_name, p.blocked && 'Blocked',
                  p.status === 'expired' && 'Registration ended'].filter(Boolean).join(' · ')}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {choices.total > choices.patrons.length && (
        <p className="text-sm text-archive mt-2">The first {choices.patrons.length} of {choices.total}. Type more of the name to find others.</p>
      )}
    </div>
  );
}
