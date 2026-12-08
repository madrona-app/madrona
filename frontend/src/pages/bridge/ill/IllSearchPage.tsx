/**
 * IllSearchPage — search every library's catalog at once, for interlibrary
 * loan.
 *
 * Route: /organizations/:orgId/bridge/ill/search   (?q, title, author, subject, isbn; request, patron)
 *
 * What is looked for is in the address, so a search can be gone back to or
 * passed on. What is found can be requested; or, looking for who else has
 * something already requested (``request``), its libraries asked for that. It
 * may be for one of the Library app's patrons (``patron``).
 * Backend: routers/ill_search.py, services/ill_search.py.
 */
import { useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import { useIllPatron } from '../../../hooks/useIllPatron';
import { usePermissions } from '../../../hooks/usePermissions';
import { illQueryIsEmpty, illSearchAt, type IllQuery, type IllTitle } from '../../../lib/api/ill';
import { doToIllRequest, getIllRequest, illRequestKeys, type IllForWhom, type IllRequest } from '../../../lib/api/illRequests';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../../lib/focusWhenLost';
import IllPatronNote from '../../../components/bridge/IllPatronNote';
import IllRequestForm from '../../../components/bridge/IllRequestForm';
import IllSearchForm from '../../../components/bridge/IllSearchForm';
import IllSearchResults from '../../../components/bridge/IllSearchResults';
import { PageHeader } from '../../../components/bridge/illUi';
import { button, linkClass } from '../../../components/bridge/illStyles';
import { paramsOf, queryOf } from '../../../components/bridge/illResults';

/** Request a title: or have these libraries asked for ``request``. */
function Request({ orgId, title: t, titleId, request, forWhom }: {
  orgId: string; title: IllTitle; titleId: string; request: IllRequest | null; forWhom?: Partial<IllForWhom>;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [placed, setPlaced] = useState<IllRequest | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState('');
  const areaRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  useFocusWhenLost(`${open} ${placed?.request_id}`, () => (open
    ? firstField(areaRef.current)
    : placed ? areaRef.current?.querySelector<HTMLElement>('a') : buttonRef.current));
  const at = (r: IllRequest) => `/organizations/${orgId}/bridge/ill/requests/${r.request_id}`;

  const ask = async () => {
    if (asking || !request) return;
    setAsking(true);
    setError('');
    try {
      const done = await doToIllRequest(orgId, request, 'lenders', {
        lenders: t.holdings.map((h) => ({ library_id: h.library_id, status: h.status, call_number: h.call_number, location: h.location })),
      });
      queryClient.setQueryData(illRequestKeys.one(orgId, done.request_id), done);
      void queryClient.invalidateQueries({ queryKey: [...illRequestKeys.all(orgId), 'list'] });
      navigate(at(done));
    } catch (err) {
      setError(getFriendlyErrorMessage(err));
      setAsking(false);
    }
  };
  return (
    <div ref={areaRef} className="mt-3">
      <p role="status" className="text-sm text-ink">
        {placed && (
          <>Requested. <Link to={at(placed)} className={linkClass}>See request {placed.number}</Link></>
        )}
      </p>
      {error && <p role="alert" className="text-sm text-semantic-error mb-2">{error}</p>}
      {open ? (
        <div className="border border-lichen rounded-lg p-4">
          <IllRequestForm orgId={orgId} title={t} forWhom={forWhom} onCancel={() => setOpen(false)}
            onPlaced={(made) => {
              queryClient.setQueryData(illRequestKeys.one(orgId, made.request_id), made);
              void queryClient.invalidateQueries({ queryKey: illRequestKeys.all(orgId) });
              setPlaced(made);
              setOpen(false);
            }} />
        </div>
      ) : !placed && (
        <button ref={buttonRef} type="button" aria-describedby={titleId} aria-disabled={asking || undefined}
          className={button.secondary} onClick={() => (request ? void ask() : setOpen(true))}>
          {request ? (asking ? 'Asking…' : 'Ask these libraries') : 'Request'}
        </button>
      )}
    </div>
  );
}

export default function IllSearchPage() {
  const { orgId = '' } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  const [params, setParams] = useSearchParams();
  const query = queryOf(params);
  const key = JSON.stringify(query);
  const requestId = params.get('request') ?? '';
  const { data } = useQuery({
    queryKey: illRequestKeys.one(orgId, requestId),
    queryFn: () => getIllRequest(orgId, requestId),
    enabled: !!requestId,
  });
  // One that can't be added to now is left alone.
  const request = requestId && data?.may.includes('lenders') ? data : null;
  const { patron, isLoading: patronLoading, failed: noPatron } = useIllPatron(orgId);
  const patronId = params.get('patron') ?? '';
  const search = (q: IllQuery) =>
    setParams({ ...paramsOf(q), ...(requestId && { request: requestId }), ...(patronId && { patron: patronId }) });
  const without = `?${new URLSearchParams(paramsOf(query))}`;
  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader icon={Search} title="Search libraries" intro="Every library’s catalog at once, with who has it in now." />
      {request && (
        <p className="bg-parchment border border-lichen rounded-lg px-6 py-3 mb-4 text-sm text-ink">
          Looking for libraries to ask for{' '}
          <Link to={`/organizations/${orgId}/bridge/ill/requests/${request.request_id}`} className={linkClass}>
            request {request.number}, {request.title}
          </Link>.{' '}
          <Link to={without} className={linkClass}>Just search</Link>
        </p>
      )}
      {!request && <IllPatronNote orgId={orgId} patron={patron} failed={noPatron} without={without} />}
      <IllSearchForm query={query} onSearch={search} />
      {!illQueryIsEmpty(query) && !patronLoading && (
        <IllSearchResults key={key} at={illSearchAt(orgId)} query={query} nowhere={hasPermission('ill.manage') && (
          <>Connect one, and choose it for its library in{' '}
            <Link to={`/organizations/${orgId}/bridge/ill/libraries`} className={linkClass}>the directory</Link>.</>
        )}>
          {hasPermission('ill.request')
            ? (t, titleId) => <Request orgId={orgId} title={t} titleId={titleId} request={request} forWhom={patron?.forWhom} />
            : undefined}
        </IllSearchResults>
      )}
      {!request && hasPermission('ill.request') && (
        <p className="text-sm text-ink mt-6">
          Not in any library’s catalog?{' '}
          <Link to={`/organizations/${orgId}/bridge/ill/requests/new${patronId && `?${new URLSearchParams({ patron: patronId })}`}`} className={linkClass}>
            Type the request in
          </Link>.
        </p>
      )}
    </div>
  );
}
