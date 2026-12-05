/**
 * LibraryPatronSignInPage — a registered patron signs in: with their card
 * number and PIN where the library allows it, or by asking for a sign-in
 * link.
 *
 * Route: /c/:orgSlug/library/patron/sign-in
 *
 * Where the library has an outside sign-in service on, a patron whose
 * account there is linked can sign in with it; one coming back from it
 * without a linked account is told how to link it.
 *
 * The link goes to the email on their patron record. The confirmation is the
 * same whether or not the address is a patron's (the API answers the same),
 * announced in a polite live region while focus stays on the form. A wrong
 * card number and a wrong PIN are refused alike.
 */
import { useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../../../lib/apiClient';
import {
  requestLibraryPatronSignInLink,
  signInServiceUrl,
  signInWithLibraryPatronPin,
  type LibraryPatronFeatures,
  type LibrarySignInService,
} from '../../../lib/api/discoverLibraryPatron';
import { PatronPageLayout } from './PatronPageLayout';
import { patronSessionKey } from './useLibraryPatronSession';
import { PATRON_LINK_CLASS, patronDoings, patronPath, serviceErrorText, takeReturn } from './patronText';

const inputClass =
  'min-h-[44px] px-3 py-2 rounded border border-archive bg-parchment-warm text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export default function LibraryPatronSignInPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  return (
    <PatronPageLayout orgSlug={orgSlug} title="Sign in">
      {({ patron, features, signInService }) => patron ? (
        <>
          <h1 className="font-serif text-3xl font-light text-ink mb-4">You are signed in</h1>
          <p className="text-ink mb-4">Signed in as {patron.display_name}.</p>
          <Link to={patronPath(orgSlug, 'account')} className={PATRON_LINK_CLASS}>Go to my account</Link>
        </>
      ) : (
        <>
          <h1 className="font-serif text-3xl font-light text-ink mb-4">Sign in to your library account</h1>
          {signInService && <ServiceSignIn orgSlug={orgSlug} service={signInService} />}
          {features.pins && <PinSignInForm orgSlug={orgSlug} features={features} />}
          <SignInForm orgSlug={orgSlug} features={features} />
          <p className="mt-8">
            <Link to={`/c/${orgSlug}/library`} className={PATRON_LINK_CLASS}>Back to the library catalog</Link>
          </p>
        </>
      )}
    </PatronPageLayout>
  );
}

/** Signing in with the library's sign-in service: a link to it, and what
 * went wrong if the patron is back from it unsigned. */
function ServiceSignIn({ orgSlug, service }: { orgSlug: string; service: LibrarySignInService }) {
  const [params] = useSearchParams();
  const problem = serviceErrorText(params.get('service_error'), service.label);
  return (
    <section aria-labelledby="patron-service-sign-in" className="mb-8">
      <h2 id="patron-service-sign-in" className="text-lg font-semibold text-forest mb-2">With {service.label}</h2>
      {problem && <p role="alert" className="mb-3 p-3 rounded border border-semantic-error/30 bg-semantic-error/10 text-semantic-error">{problem}</p>}
      <a href={signInServiceUrl(orgSlug)} className="btn btn-primary inline-flex items-center min-h-[44px] focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2">
        Sign in with {service.label}
      </a>
      <p className="text-sm text-archive mt-2">
        The first time, sign in below with your card or email, then link your {service.label} account from your account page.
      </p>
    </section>
  );
}

function PinSignInForm({ orgSlug, features }: { orgSlug: string; features: LibraryPatronFeatures }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [card, setCard] = useState('');
  const [pin, setPin] = useState('');
  const [fieldError, setFieldError] = useState('');
  const [failure, setFailure] = useState('');
  const [sending, setSending] = useState(false);
  const cardRef = useRef<HTMLInputElement>(null);
  const pinRef = useRef<HTMLInputElement>(null);
  const doings = patronDoings(features);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (sending) return;
    setFailure('');
    if (!card.trim() || !pin) {
      setFieldError(!card.trim() ? 'Enter the number on your library card.' : 'Enter your PIN.');
      (!card.trim() ? cardRef : pinRef).current?.focus();
      return;
    }
    setFieldError('');
    setSending(true);
    try {
      await signInWithLibraryPatronPin(orgSlug, card.trim(), pin);
      await queryClient.invalidateQueries({ queryKey: patronSessionKey(orgSlug) });
      navigate(takeReturn(orgSlug) ?? patronPath(orgSlug, 'account'));
    } catch (err) {
      setPin('');
      setFailure(err instanceof ApiError && err.status === 429
        ? 'Too many tries from here. Wait 15 minutes, then try again.'
        : err instanceof ApiError && err.status === 400
          ? err.message
          : 'You could not be signed in. Try again in a moment.');
      pinRef.current?.focus();
    } finally {
      setSending(false);
    }
  };

  return (
    <section aria-labelledby="patron-pin-sign-in" className="mb-10">
      <h2 id="patron-pin-sign-in" className="text-lg font-semibold text-forest mb-2">With your card and PIN</h2>
      <p className="text-ink mb-4 max-w-prose">
        See what you have on loan, your holds and your requests{doings ? `, and ${doings}` : ''}. No PIN yet? Sign in
        with an emailed link below and choose one, or ask the library.
      </p>
      <form onSubmit={(e) => void submit(e)} noValidate className="max-w-md flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <label htmlFor="patron-sign-in-card" className="text-sm font-medium text-ink">Library card number</label>
          <input
            ref={cardRef}
            id="patron-sign-in-card"
            name="card_number"
            autoComplete="username"
            required
            aria-required="true"
            value={card}
            onChange={(e) => setCard(e.target.value)}
            aria-invalid={fieldError && !card.trim() ? true : undefined}
            aria-describedby={fieldError ? 'patron-sign-in-pin-error' : undefined}
            className={inputClass}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="patron-sign-in-pin" className="text-sm font-medium text-ink">PIN</label>
          <input
            ref={pinRef}
            id="patron-sign-in-pin"
            name="pin"
            type="password"
            autoComplete="current-password"
            required
            aria-required="true"
            value={pin}
            onChange={(e) => setPin(e.target.value)}
            aria-invalid={fieldError && card.trim() && !pin ? true : undefined}
            aria-describedby={fieldError ? 'patron-sign-in-pin-error' : undefined}
            className={inputClass}
          />
          {fieldError && <p id="patron-sign-in-pin-error" className="text-sm text-semantic-error">{fieldError}</p>}
        </div>
        <div>
          <button type="submit" className="btn-primary min-h-[44px]" aria-disabled={sending || undefined}>
            {sending ? 'Signing in…' : 'Sign in'}
          </button>
        </div>
        {failure && <p role="alert" className="text-sm text-semantic-error">{failure}</p>}
      </form>
    </section>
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
    <section aria-labelledby={features.pins ? 'patron-link-sign-in' : undefined}>
      {features.pins ? (
        <>
          <h2 id="patron-link-sign-in" className="text-lg font-semibold text-forest mb-2">With a link sent to your email</h2>
          <p className="text-ink mb-4 max-w-prose">
            Enter the email address the library has for you and we will email you a link that signs you in. The link
            works once and expires after 15 minutes. Signed in, you can choose a new PIN. Not registered yet? Ask the
            library.
          </p>
        </>
      ) : (
        <p className="text-ink mb-6 max-w-prose">
          If the library has registered you, you can see what you have on loan, your holds and your requests
          {doings ? `, and ${doings}` : ''}. Enter the email address the library has for you and we will email you a
          link that signs you in. The link works once and expires after 15 minutes. There is no password. Not
          registered yet? Ask the library.
        </p>
      )}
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
            className={inputClass}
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
    </section>
  );
}
