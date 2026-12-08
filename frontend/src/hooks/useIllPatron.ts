/**
 * The library's patron that something is being asked for on interlibrary loan,
 * having come from their page in the Library app (``?patron``).
 */
import { useContext } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { AuthContext } from '../contexts/AuthContext';
import { getLibraryPatron } from '../lib/api/library';
import type { IllForWhom } from '../lib/api/illRequests';
import { usePermissions } from './usePermissions';

export interface IllPatron { id: string; name: string; card: string | null; forWhom: Partial<IllForWhom> }

export function useIllPatron(orgId: string): { patron: IllPatron | null; isLoading: boolean; failed: boolean } {
  const [params] = useSearchParams();
  const id = params.get('patron') ?? '';
  const { hasPermission } = usePermissions();
  const library = useContext(AuthContext)?.hasAppAccess('library') ?? false;
  const enabled = !!id && library && hasPermission('library.patrons.view');
  const { data, isLoading, isError } = useQuery({
    queryKey: ['library-patron', orgId, id],
    queryFn: () => getLibraryPatron(orgId, id),
    enabled,
  });
  if (!data || !enabled) return { patron: null, isLoading: enabled && isLoading, failed: enabled && isError };
  const name = [data.given_names, data.family_name].filter(Boolean).join(' ');
  return {
    patron: {
      id, name, card: data.card_number,
      forWhom: { patron_name: name, patron_barcode: data.card_number, patron_email: data.email, patron_phone: data.phone },
    },
    isLoading: false,
    failed: false,
  };
}
