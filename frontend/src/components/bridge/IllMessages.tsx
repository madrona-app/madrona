/** IllMessages — what a request's two libraries have written each other. */
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { doToIllRequest, illRequestKeys, readIllMessages, type IllRequest } from '../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import { formatDateTime } from '@/lib/formatters';
import { Labelled, Section } from './illUi';
import { button, fieldClass } from './illStyles';

export default function IllMessages({ orgId, request, canWrite, onSent }: {
  orgId: string;
  request: IllRequest;
  canWrite: boolean;
  onSent: (request: IllRequest) => void;
}) {
  const queryClient = useQueryClient();
  const [body, setBody] = useState('');
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [sending, setSending] = useState(false);
  const read = useRef('');
  const last = request.messages.at(-1)?.message_id ?? '';

  // Once they have been shown, they have been read.
  useEffect(() => {
    if (!request.unread || read.current === last) return;
    read.current = last;
    readIllMessages(orgId, request.request_id)
      .then(() => queryClient.invalidateQueries({ queryKey: [...illRequestKeys.all(orgId), 'list'] }))
      .catch(() => undefined);
  }, [orgId, request.request_id, request.unread, last, queryClient]);

  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (sending) return;
    if (!body.trim()) {
      setError('Write the message first.');
      return;
    }
    setSending(true);
    setError('');
    try {
      const done = await doToIllRequest(orgId, request, 'message', { note: body.trim() });
      setBody('');
      setStatus('Sent');
      onSent(done);
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
    } finally {
      setSending(false);
    }
  };
  // A library outside the group hears only through a system that tells it.
  const heard = !request.outside || request.outside.how === 'iso18626';
  const may = canWrite && heard && request.may.includes('message');
  if (!may && !request.messages.length) return null;
  const other = request.sides.length === 2
    ? 'both libraries'
    : request.sides[0] === 'borrower' ? request.lender?.name : request.borrower.name;
  return (
    <Section title="Messages">
      <p role="status" className="sr-only">{status}</p>
      {request.messages.length > 0 && (
        <ul className="space-y-3 mb-4">
          {request.messages.map((m) => (
            <li key={m.message_id} className="border-l-2 border-lichen pl-3">
              <p className="text-sm text-ink whitespace-pre-line break-words">{m.body}</p>
              <p className="text-xs text-archive">
                {[m.library ?? 'Whoever runs interlibrary loan', m.who, formatDateTime(m.at)].filter(Boolean).join(' · ')}
              </p>
            </li>
          ))}
        </ul>
      )}
      {may && (
        <form onSubmit={(e) => void send(e)} noValidate aria-label="New message" className="space-y-2">
          <Labelled label={`Write to ${other}`}>
            {(ids) => (
              <textarea {...ids} rows={2} value={body} maxLength={2000} className={fieldClass}
                onChange={(e) => { setBody(e.target.value); setStatus(''); }} />
            )}
          </Labelled>
          {error && <p role="alert" className="text-sm text-semantic-error">{error}</p>}
          <button type="submit" aria-disabled={sending || undefined} className={button.secondary}>{sending ? 'Sending…' : 'Send'}</button>
        </form>
      )}
    </Section>
  );
}
