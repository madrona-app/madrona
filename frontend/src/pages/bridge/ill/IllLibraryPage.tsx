/**
 * IllLibraryPage — one library in the interlibrary loan directory: who to ask
 * for, where books are sent, when it is open, what it lends, and its staff.
 *
 * Routes: /organizations/:orgId/bridge/ill/libraries/:libraryId
 *         /organizations/:orgId/bridge/ill/libraries/new
 *
 * Anyone with ill.view sees an entry; its library's managers and those with
 * ill.manage change it. Backend: routers/ill_libraries.py.
 */
import { useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Building2 } from 'lucide-react';
import {
  deleteIllLibrary, getIllLibrary, getIllMe, ILL_FORMATS, ILL_KIND_LABELS, ILL_NOTIFY_LABELS, illKeys, type IllLibrary,
} from '../../../lib/api/ill';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { firstField, useFocusWhenLost } from '../../../lib/focusWhenLost';
import { formatDayShort, formatNumber } from '@/lib/formatters';
import { usePermissions } from '../../../hooks/usePermissions';
import { MadronaLoader } from '../../../components/ui/MadronaLoader';
import ConfirmDialog from '../../../components/ConfirmDialog';
import IllClosures from '../../../components/bridge/IllClosures';
import IllLibraryForm from '../../../components/bridge/IllLibraryForm';
import IllPreferences from '../../../components/bridge/IllPreferences';
import IllStaff from '../../../components/bridge/IllStaff';
import { PageHeader, Section } from '../../../components/bridge/illUi';
import { button, linkClass } from '../../../components/bridge/illStyles';
import { DAYS } from '../../../components/bridge/illEntry';

function Facts({ facts }: { facts: [string, ReactNode][] }) {
  const given = facts.filter(([, v]) => v);
  if (!given.length) return <p className="text-sm text-ink">Not given.</p>;
  return (
    <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
      {given.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-archive">{label}</dt>
          <dd className="text-ink whitespace-pre-line break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const days = (n: number) => `${formatNumber(n)} ${n === 1 ? 'day' : 'days'}`;

function Entry({ orgId, library: l }: { orgId: string; library: IllLibrary }) {
  const place = [l.city, l.state].filter(Boolean).join(', ');
  const address = [l.street, [place, l.postal_code].filter(Boolean).join(' ')].filter(Boolean).join('\n');
  return (
    <>
      <Section title="Who to ask for">
        <Facts facts={[
          ['Name', l.contact_name],
          ['Email', l.email && <a href={`mailto:${l.email}`} className={linkClass}>{l.email}</a>],
          ['Phone', l.phone],
          ['Website', l.website && <a href={l.website} className={linkClass}>{l.website}</a>],
          ['Emailed', l.may_edit && !l.outside && ILL_NOTIFY_LABELS[l.notify]],
        ]} />
      </Section>
      <Section title="Where books are sent">
        <Facts facts={[['Address', address], ['Courier stop', l.courier_stop], ['Note', l.delivery_note]]} />
      </Section>
      <Section title="Lending and borrowing">
        <Facts facts={[
          ['Lends to the others', l.lends ? 'Yes' : 'No'],
          ['Borrows from the others', l.borrows ? 'Yes' : 'No'],
          ['Lends for', l.loan_days != null && days(l.loan_days)],
          ['Renewed', l.max_renewals != null && (l.max_renewals === 0 ? 'Never' : l.max_renewals === 1 ? 'Once' : `Up to ${formatNumber(l.max_renewals)} times`)],
          ['A renewal adds', l.renewal_days != null && days(l.renewal_days)],
          ['Requests at once', l.may_edit && l.lend_at_once != null && formatNumber(l.lend_at_once)],
          ['Doesn’t lend', l.formats_not_lent.map((f) => ILL_FORMATS[f] ?? f).join(', ')],
          ['Policy', l.lending_policy],
        ]} />
      </Section>
      <Section title="Hours">
        <Facts facts={Object.keys(l.hours).length ? DAYS.map(([day, label]) => [label, l.hours[day] || 'Closed']) : []} />
      </Section>
      {l.may_manage && (
        <Section title={l.outside ? 'How it’s reached' : 'Catalog'}>
          <Facts facts={[
            ['Reached through', l.outside && (l.system_id
              ? <Link to={`/organizations/${orgId}/bridge/setup/connectors/${l.system_id}`} className={linkClass}>{l.system_name}</Link>
              : 'Nothing: it’s asked by hand')],
            ['Searched through', !l.outside && (l.connector_instance_id
              ? <Link to={`/organizations/${orgId}/bridge/setup/connectors/${l.connector_instance_id}`} className={linkClass}>{l.connection_name}</Link>
              : 'Nothing: choose its connection in Change')],
            ['Codes on its copies', l.branch_codes.join(', ')],
            ['Symbol', l.symbol],
            ['Note', l.admin_note],
          ]} />
        </Section>
      )}
    </>
  );
}

export default function IllLibraryPage() {
  const { orgId = '', libraryId = '' } = useParams<{ orgId: string; libraryId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = usePermissions();
  const isNew = libraryId === '' || libraryId === 'new';
  const [changing, setChanging] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [problem, setProblem] = useState('');
  const [status, setStatus] = useState('');
  const changeRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLDivElement>(null);
  useFocusWhenLost(changing, () => (changing ? firstField(formRef.current) : changeRef.current));
  const list = `/organizations/${orgId}/bridge/ill/libraries`;
  const { data: library, error, isLoading } = useQuery({
    queryKey: illKeys.library(orgId, libraryId),
    queryFn: () => getIllLibrary(orgId, libraryId),
    enabled: !isNew,
  });
  const { data: me } = useQuery({ queryKey: illKeys.me(orgId), queryFn: () => getIllMe(orgId) });
  const mine = !!me?.libraries.some((l) => l.library_id === libraryId);
  const keep = (saved: IllLibrary) => {
    queryClient.setQueryData(illKeys.library(orgId, saved.library_id), saved);
    void queryClient.invalidateQueries({ queryKey: illKeys.libraries(orgId), exact: true });
    void queryClient.invalidateQueries({ queryKey: illKeys.connections(orgId) });
    void queryClient.invalidateQueries({ queryKey: illKeys.systems(orgId) });
  };

  if (isNew) {
    return (
      <div className="max-w-4xl mx-auto">
        <PageHeader icon={Building2} title="Add a library" />
        {hasPermission('ill.manage')
          ? (
            <IllLibraryForm orgId={orgId} everything onCancel={() => navigate(list)}
              onSaved={(saved) => { keep(saved); navigate(`${list}/${saved.library_id}`, { replace: true }); }} />
          )
          : <p className="text-sm text-ink">Adding a library takes the permission to run interlibrary loan.</p>}
      </div>
    );
  }
  if (isLoading) return <MadronaLoader />;
  if (!library) {
    return (
      <div className="max-w-4xl mx-auto text-sm">
        <p role="alert" className="text-semantic-error">{getFriendlyErrorMessage(error)}</p>
        <Link to={list} className={linkClass}>All libraries</Link>
      </div>
    );
  }
  const remove = async () => {
    setDeleting(false);
    try {
      await deleteIllLibrary(orgId, libraryId);
      void queryClient.invalidateQueries({ queryKey: illKeys.libraries(orgId), exact: true });
      navigate(list, { replace: true });
    } catch (err) {
      setProblem(getFriendlyErrorMessage(err));
    }
  };
  return (
    <div className="max-w-4xl mx-auto">
      <p className="mb-2 text-sm"><Link to={list} className={linkClass}>All libraries</Link></p>
      <PageHeader icon={Building2} title={library.name}
        intro={[
          library.code, ILL_KIND_LABELS[library.kind], library.outside && 'Outside the group',
          !library.is_active && (library.outside ? 'Not in use now' : 'Not in the group now'),
          library.closed_until && `Closed until ${formatDayShort(library.closed_until)}`,
        ].filter(Boolean).join(' · ')}
        action={library.may_edit && !changing && (
          <div className="flex flex-wrap gap-2">
            <button ref={changeRef} type="button" className={button.primary} onClick={() => { setStatus(''); setChanging(true); }}>Change</button>
            {library.may_manage && <button type="button" className={button.tertiary} onClick={() => setDeleting(true)}>Delete</button>}
          </div>
        )} />
      <p role="status" className="sr-only">{status}</p>
      {problem && <p role="alert" className="text-sm text-semantic-error mb-3">{problem}</p>}
      {changing ? (
        <div ref={formRef}>
          <IllLibraryForm orgId={orgId} library={library} everything={library.may_manage} onCancel={() => setChanging(false)}
            onSaved={(saved) => { keep(saved); setChanging(false); setStatus('Saved'); }} />
        </div>
      ) : (
        <>
          <Entry orgId={orgId} library={library} />
          {(library.may_edit || mine) && library.borrows && !library.outside && <IllPreferences orgId={orgId} libraryId={libraryId} />}
          <IllClosures orgId={orgId} libraryId={libraryId} title="Closed days" closures={library.closures} canEdit={library.may_edit}
            onChanged={() => queryClient.invalidateQueries({ queryKey: illKeys.libraries(orgId) })} />
          {library.may_edit && !library.outside && <IllStaff orgId={orgId} library={library} onChanged={keep} />}
        </>
      )}
      <ConfirmDialog isOpen={deleting} onClose={() => setDeleting(false)} onConfirm={() => void remove()}
        title={`Delete ${library.name}?`} confirmText="Delete" confirmStyle="danger"
        message="Its entry, closed days and staff list go with it. Its catalog’s connection stays. To keep its entry, take it out of the group instead." />
    </div>
  );
}
