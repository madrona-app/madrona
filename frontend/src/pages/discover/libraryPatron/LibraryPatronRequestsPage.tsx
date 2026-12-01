/**
 * LibraryPatronRequestsPage — the old address of a patron's requests.
 *
 * Route: /c/:orgSlug/library/patron/requests
 *
 * Requests are on the patron's account page now, with their loans and
 * holds; a bookmark of this page opens that one.
 */
import { Navigate, useParams } from 'react-router-dom';
import { patronPath } from './patronText';

export default function LibraryPatronRequestsPage() {
  const { orgSlug = '' } = useParams<{ orgSlug: string }>();
  return <Navigate to={patronPath(orgSlug, 'account')} replace />;
}
