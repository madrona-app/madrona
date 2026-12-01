/**
 * LibraryPatronSignInPage — a registered patron asks for a sign-in link.
 *
 * Route: /c/:orgSlug/library/patron/sign-in
 *
 * The link goes to the email on their patron record. The confirmation is the
 * same whether or not the address is a patron's (the API answers the same),
 * announced in a polite live region while focus stays on the form.
 */
import { useRef, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../../../lib/apiClient';
import { requestLibraryPatronSignInLink, type LibraryPatronFeatures } from '../../../lib/api/discoverLibraryPatron';
import { PatronPageLayout } from './PatronPageLayout';
import { PATRON_LINK_CLASS, patronDoings, patronPath } from './patronText';

export default function LibraryPatronSignInPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  return (
    <PatronPageLayout orgSlug={orgSlug} title="Sign in">
      {({ patron, features }) => patron ? (
        <>
          <h1 className="font-serif text-3xl font-light text-ink mb-4">You are signed in</h1>
          <p className="text-ink mb-4">Signed in as {patron.display_name}.</p>
          <Link to={patronPath(orgSlug, 'account')} className={PATRON_LINK_CLASS}>Go to my account</Link>
        </>
      ) : <SignInForm orgSlug={orgSlug} features={features} />}
    </PatronPageLayout>
  );
}

function SignInForm({ orgSlug, features }: { orgSlug: string; features: LibraryPatronFeatures }) {
  const [email, setEmail] = useState('');
  const [fieldError, setFieldError] = useState('');
  const [status, setStatus] = useState('');
  const [failure, setFailure] = useState('');
  const [sending, setSending] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const doings = patronDoings(features);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    // Not disabled while sending (a disabled button drops keyboard focus).
    if (sending) return;
    setFailure('');
    const value = email.trim();
    if (!value || !value.includes('@')) {
      setFieldError('Enter your email address, for example name@example.org.');
      setStatus('');
      inputRef.current?.focus();
      return;
    }
    setFieldError('');
    setSending(true);
    setStatus('');
    try {
      setStatus(await requestLibraryPatronSignInLink(orgSlug, value));
    } catch (err) {
      setFailure(err instanceof ApiError && err.status === 429
        ? 'Too many sign-in requests. Wait 15 minutes, then try again.'
        : 'The sign-in link could not be requested. Try again in a moment.');
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      <h1 className="font-serif text-3xl font-light text-ink mb-4">Sign in to your library account</h1>
      <p className="text-ink mb-6 max-w-prose">
        If the library has registered you, you can see what you have on loan, your holds and your requests
        {doings ? `, and ${doings}` : ''}. Enter the email address the library has for you and we will email you a
        link that signs you in. The link works once and expires after 15 minutes. There is no password. Not registered
        yet? Ask the library.
      </p>
      <form onSubmit={(e) => void submit(e)} noValidate className="max-w-md flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <label htmlFor="patron-sign-in-email" className="text-sm font-medium text-ink">Email address</label>
          <input
            ref={inputRef}
            id="patron-sign-in-email"
            name="email"
            type="email"
            autoComplete="email"
            inputMode="email"
            required
            aria-required="true"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={fieldError ? true : undefined}
            aria-describedby={fieldError ? 'patron-sign-in-email-error' : undefined}
            className="min-h-[44px] px-3 py-2 rounded border border-archive bg-parchment-warm text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2"
          />
          {fieldError && <p id="patron-sign-in-email-error" className="text-sm text-semantic-error">{fieldError}</p>}
        </div>
        <div>
          <button type="submit" className="btn-primary min-h-[44px]" aria-disabled={sending || undefined}>
            {sending ? 'Sending…' : 'Email me a sign-in link'}
          </button>
        </div>
        <p role="status" aria-live="polite" className="text-sm text-ink min-h-[1.25rem]">{status}</p>
        {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
      </form>
      <p className="mt-8">
        <Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>Back to the library catalog</Link>
      </p>
    </>
  );
}
