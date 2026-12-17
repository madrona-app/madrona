/**
 * The form a visitor uses to ask for a summary of this visit by email.
 *
 * Two separate consents: the summary of this visit, and, only if they tick
 * the box, being kept posted. The box is never pre-ticked. What is kept, and
 * for how long, is in backend/app/services/visitor_data.py.
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { Mail, X } from 'lucide-react';
import { useAccessibleModal } from '../../../hooks/useAccessibleModal';
import { askForVisitSummary, GuideRequestError } from '../../../lib/visitorSession';
import type { VisitStrings } from '../../../lib/i18n/visitStrings';

interface VisitSummaryPromptProps {
  orgSlug: string;
  strings: VisitStrings;
  onClose: () => void;
  /** Called once the summary has been asked for. */
  onSent?: () => void;
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function VisitSummaryPrompt({ orgSlug, strings, onClose, onSent }: VisitSummaryPromptProps) {
  const [email, setEmail] = useState('');
  const [keepPosted, setKeepPosted] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Focus lands on the first focusable element (the email field); the Close
  // button comes last in the DOM so it does not take initial focus. Keep the
  // modal hook's close handler stable even if the parent passes an inline
  // onClose, so focus is not reset on every render.
  const onCloseRef = useRef(onClose);
  useEffect(() => { onCloseRef.current = onClose; }, [onClose]);
  const stableClose = useCallback(() => onCloseRef.current(), []);
  const { modalRef, titleId } = useAccessibleModal({ isOpen: true, onClose: stableClose, titlePrefix: 'visit-summary' });

  const handleSubmit = useCallback(async (e: React.FormEvent) => {
    e.preventDefault();
    const address = email.trim();
    if (!EMAIL.test(address) || address.length > 254) {
      setError(strings.errorEmail);
      return;
    }
    setSending(true);
    try {
      await askForVisitSummary(orgSlug, address, keepPosted);
      setSubmitted(true);
      onSent?.();
    } catch (err) {
      const status = err instanceof GuideRequestError ? err.status : 0;
      setError(status === 400 ? strings.errorEmail : status === 429 ? strings.errorRateLimit : strings.errorGeneric);
    } finally {
      setSending(false);
    }
  }, [email, keepPosted, orgSlug, strings, onSent]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 backdrop-blur-sm">
      <div
        ref={modalRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="relative w-full max-w-sm mx-4 rounded-lg border border-lichen bg-parchment p-6 shadow-xl"
      >
        {submitted ? (
          <div className="text-center py-4" role="status">
            <Mail size={32} className="mx-auto text-bark mb-3" aria-hidden="true" />
            <p id={titleId} className="text-sm text-ink font-medium">{strings.sent}</p>
          </div>
        ) : (
          <>
            <div className="flex items-center gap-2 mb-3 pr-6">
              <Mail size={20} className="text-bark shrink-0" aria-hidden="true" />
              <h3 id={titleId} className="text-sm font-medium text-ink">{strings.promptTitle}</h3>
            </div>
            <p className="text-xs text-archive mb-4">{strings.promptBody}</p>
            <form onSubmit={handleSubmit} noValidate>
              <div className="flex gap-2">
                <input
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={e => { setEmail(e.target.value); setError(null); }}
                  aria-label={strings.emailLabel}
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? 'visit-summary-error visit-summary-privacy' : 'visit-summary-privacy'}
                  placeholder={strings.emailLabel}
                  className="min-w-0 flex-1 rounded border border-lichen bg-parchment px-3 py-2 text-sm text-ink placeholder:text-archive focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-1"
                />
                <button
                  type="submit"
                  disabled={!email.trim() || sending}
                  className="rounded px-4 py-2 text-sm font-medium text-parchment transition-colors disabled:opacity-30"
                  style={{ backgroundColor: 'var(--c-primary, #1F3A2E)' }}
                >
                  {strings.send}
                </button>
              </div>
              <label className="mt-3 flex items-start gap-2 text-xs text-ink">
                <input
                  type="checkbox"
                  checked={keepPosted}
                  onChange={e => setKeepPosted(e.target.checked)}
                  className="mt-0.5"
                />
                <span>{strings.keepPosted}</span>
              </label>
            </form>
            {error && (
              <p id="visit-summary-error" role="alert" className="mt-2 text-xs text-semantic-error">{error}</p>
            )}
            <p id="visit-summary-privacy" className="mt-2 text-xs text-archive">{strings.promptPrivacy}</p>
          </>
        )}
        <button
          type="button"
          onClick={onClose}
          className="absolute top-3 right-3 p-1 text-archive hover:text-ink transition-colors"
          aria-label={strings.close}
        >
          <X size={18} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
