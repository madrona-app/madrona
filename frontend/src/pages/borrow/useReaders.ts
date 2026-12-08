/** What the pages for interlibrary loan's readers share: the group whose they
 *  are, who is signed in, and which library is theirs. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ApiError } from '../../lib/apiClient';
import { getReaderPages, getReaderSession, readerKeys, type Reader, type ReaderLibrary } from '../../lib/api/illReaders';

/** The group; null data until it's known, and an error if there isn't one. */
export function useReaderPages(slug: string) {
  return useQuery({
    queryKey: readerKeys.pages(slug),
    queryFn: () => getReaderPages(slug),
    staleTime: 5 * 60_000,
    retry: (failures, error) => failures < 2 && !(error instanceof ApiError && error.status === 404),
  });
}

export function useReader(slug: string): { reader: Reader | null; isLoading: boolean } {
  const { data, isLoading } = useQuery({
    queryKey: readerKeys.session(slug),
    queryFn: () => getReaderSession(slug),
    staleTime: 60_000,
    retry: false,
  });
  return { reader: data?.reader ?? null, isLoading };
}

const savedAt = (slug: string) => `borrow-library:${slug}`;

function saved(slug: string): string {
  try {
    return window.localStorage.getItem(savedAt(slug)) ?? '';
  } catch {
    return '';
  }
}

/** The reader's library: the one they are signed in with, or the one chosen
 *  here last. Nothing else about them is kept: the computer may be anyone's. */
export function useMyLibrary(slug: string, libraries: ReaderLibrary[], reader: Reader | null) {
  const [chosen, setChosen] = useState(() => saved(slug));
  const choose = (id: string) => {
    setChosen(id);
    try {
      window.localStorage.setItem(savedAt(slug), id);
    } catch {
      // It is asked for again next time.
    }
  };
  const id = reader?.library_id ?? chosen;
  return { library: libraries.find((l) => l.library_id === id) ?? null, choose };
}
