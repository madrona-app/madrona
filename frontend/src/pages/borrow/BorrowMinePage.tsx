/**
 * BorrowMinePage — what a reader has asked for. They sign in with their
 * library card, if their library's system can check it; or have links emailed
 * to them.
 *
 * Route: /borrow/:orgSlug/mine
 */
import { useEffect, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Helmet } from 'react-helmet-async';
import { ApiError } from '../../lib/apiClient';
import {
  emailReaderLinks, getMyReaderRequests, readerKeys, readerMessage, readerSignIn, type ReaderLibrary, type ReaderRequest,
} from '../../lib/api/illReaders';
import { formatDayShort } from '@/lib/formatters';
import { MadronaLoader } from '../../components/ui/MadronaLoader';
import { Labelled, Section } from '../../components/bridge/illUi';
import { button, fieldClass, linkClass } from '../../components/bridge/illStyles';
import { isOver, readerSentence, readerStatus } from './readerText';
import { useMyLibrary, useReader, useReaderPages } from './useReaders';

function SignIn({ slug, libraries, library, onLibrary }: {
  slug: string;
  /** Those whose cards can be checked. */
  libraries: ReaderLibrary[];
  library: ReaderLibrary | null;
  onLibrary: (id: string) => void;
}) {
  const queryClient = useQueryClient();
  const [card, setCard] = useState('');
  const [pin, setPin] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const chosen = libraries.find((l) => l.library_id === library?.library_id);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!chosen || !card.trim() || !pin) {
      setError(!chosen ? 'Choose your library.' : !card.trim() ? 'Give your library card number.' : 'Give your PIN or password.');
      return;
    }
    setError('');
    setBusy(true);
    try {
      queryClient.setQueryData(readerKeys.session(slug), await readerSignIn(slug, chosen.library_id, card.trim(), pin));
    } catch (err) {
      setPin('');
      setError(readerMessage(err));
      setBusy(false);
    }
  };
  return (
    <Section title="With your library card">
      <form onSubmit={(e) => void submit(e)} noValidate aria-label="Sign in" className="space-y-3 max-w-md">
        <Labelled label="Your library" hint="If yours isn’t listed, use your email instead.">
          {(ids) => (
            <select {...ids} value={chosen?.library_id ?? ''} className={fieldClass} onChange={(e) => onLibrary(e.target.value)}>
              <option value="">Choose your library</option>
              {libraries.map((l) => <option key={l.library_id} value={l.library_id}>{l.name}</option>)}
            </select>
          )}
        </Labelled>
        <Labelled label="Library card number">
          {(ids) => <input {...ids} value={card} maxLength={80} autoComplete="username" onChange={(e) => setCard(e.target.value)} className={fieldClass} />}
        </Labelled>
        <Labelled label="PIN or password">
          {(ids) => (
            <input {...ids} type="password" value={pin} maxLength={80} autoComplete="current-password"
              onChange={(e) => setPin(e.target.value)} className={fieldClass} />
          )}
        </Labelled>
        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <button type="submit" aria-disabled={busy || undefined} className={button.primary}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </Section>
  );
}

function Links({ slug }: { slug: string }) {
  const [email, setEmail] = useState('');
  const [error, setError] = useState('');
  const [said, setSaid] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setSaid('');
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
      setError('Give your whole email address.');
      return;
    }
    setError('');
    setBusy(true);
    try {
      setSaid((await emailReaderLinks(slug, email.trim())).message);
    } catch (err) {
      setError(readerMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Section title="With your email" intro="We’ll email you a link to each thing you’re waiting for or have.">
      <form onSubmit={(e) => void submit(e)} noValidate aria-label="Have links emailed" className="space-y-3 max-w-md">
        <Labelled label="Email" hint="The address you gave when you asked.">
          {(ids) => (
            <input {...ids} type="email" value={email} maxLength={255} autoComplete="email" className={fieldClass}
              onChange={(e) => setEmail(e.target.value)} />
          )}
        </Labelled>
        {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
        <p role="status" className="text-sm text-ink empty:hidden">{said}</p>
        <button type="submit" aria-disabled={busy || undefined} className={button.secondary}>{busy ? 'Sending…' : 'Email me'}</button>
      </form>
    </Section>
  );
}

function Requests({ slug, title, requests, none }: { slug: string; title: string; requests: ReaderRequest[]; none?: string }) {
  if (!requests.length && !none) return null;
  return (
    <Section title={title}>
      {!requests.length ? <p>{none}</p> : (
        <ul className="divide-y divide-lichen">
          {requests.map((r) => (
            <li key={r.request_id} className="py-3">
              <p>
                <Link to={`/borrow/${slug}/requests/${r.request_id}`} className={`font-medium ${linkClass}`}>{r.title}</Link>
                {r.author && <span className="text-archive"> {r.author}</span>}
              </p>
              <p className="text-sm">
                <span className={`font-medium ${r.overdue ? 'text-semantic-error' : ''}`}>{readerStatus(r)}.</span> {readerSentence(r)}
              </p>
              <p className="text-xs text-archive">Asked for on {formatDayShort(r.asked_at)}</p>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Mine({ slug }: { slug: string }) {
  const { data, error, isLoading } = useQuery({ queryKey: readerKeys.mine(slug), queryFn: () => getMyReaderRequests(slug), retry: false });
  const queryClient = useQueryClient();
  // They're signed out after a while, and then sign in again.
  const signedOut = error instanceof ApiError && error.status === 401;
  useEffect(() => {
    if (signedOut) queryClient.setQueryData(readerKeys.session(slug), { reader: null });
  }, [signedOut, queryClient, slug]);
  if (isLoading) return <div className="flex justify-center py-12"><MadronaLoader /></div>;
  if (!data) return <p role="alert" className="text-semantic-error">{readerMessage(error)}</p>;
  return (
    <>
      <Requests slug={slug} title="Now" requests={data.items.filter((r) => !isOver(r))} none="You aren’t waiting for anything, and have nothing to bring back." />
      <Requests slug={slug} title="Before" requests={data.items.filter(isOver)} />
    </>
  );
}

export default function BorrowMinePage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  const { data: pages } = useReaderPages(orgSlug);
  const { reader, isLoading } = useReader(orgSlug);
  const libraries = pages?.libraries ?? [];
  const { library, choose } = useMyLibrary(orgSlug, libraries, reader);
  const checked = libraries.filter((l) => l.checks_cards);
  return (
    <div className="max-w-3xl mx-auto">
      <Helmet><meta name="robots" content="noindex" /></Helmet>
      <h1 className="text-2xl font-semibold text-ink mb-4">My requests</h1>
      {isLoading ? <div className="flex justify-center py-12"><MadronaLoader /></div> : reader ? <Mine slug={orgSlug} /> : (
        <>
          {checked.length > 0 && <SignIn slug={orgSlug} libraries={checked} library={library} onLibrary={choose} />}
          <Links slug={orgSlug} />
        </>
      )}
    </div>
  );
}
