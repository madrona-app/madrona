import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { MediaLibraryLinker, type LinkedMediaItem } from '../collections/MediaLibraryLinker';
import { getFriendlyErrorMessage } from '../../lib/apiClient';
import {
  findLibraryRecordCover,
  ITEM_MEDIA_USAGE_TYPES,
  linkBibMedia,
  listBibMedia,
  RECORD_MEDIA_USAGE_TYPES,
  setPrimaryBibMedia,
  unlinkBibMedia,
  updateBibMedia,
  type BibMediaTarget,
} from '../../lib/api/library';
import { useAuth } from '../../hooks/useAuth';

interface Props {
  orgId: string;
  target: BibMediaTarget;
  canEdit: boolean;
  /** Names what the media belongs to, for headings ("Media for copy T0001"). */
  title: string;
  /** Called after any change, with the new number of linked files. */
  onChange?: (count: number) => void;
  /** Level of the media list's heading, under the section that holds it. */
  headingLevel?: 2 | 3 | 4;
  /** A record's ISBN: with it and no cover yet, staff may find one by it. */
  isbn?: string | null;
}

const COVER_SAID: Record<string, string> = {
  added: 'Found a cover and added it. Its thumbnail is being made.',
  has_cover: 'This record has a cover already.',
  no_isbn: 'This record has no ISBN to look a cover up by.',
  not_found: 'No cover was found for this ISBN.',
};

const libraryMediaKey = (orgId: string, target: BibMediaTarget) =>
  ['library-media', orgId, target.kind, target.kind === 'record' ? target.recordId : target.itemId];

/**
 * Media on a library record (covers, title pages, digitized pages) or on one
 * item (its binding, a bookplate, an inscription). The same media linker
 * every app uses; files come from the Media app's library.
 */
export function LibraryMedia({ orgId, target, canEdit, title, onChange, headingLevel = 3, isbn }: Props) {
  const queryClient = useQueryClient();
  const { hasAppAccess } = useAuth();
  const key = libraryMediaKey(orgId, target);
  const { data, isLoading } = useQuery({ queryKey: key, queryFn: () => listBibMedia(orgId, target) });

  const linked: LinkedMediaItem[] = (data?.media ?? []).map((m) => ({
    link_id: m.media_id,
    media_id: m.media_id,
    is_primary: m.is_primary,
    caption_override: m.caption_override ?? undefined,
    usage_type: m.usage_type ?? undefined,
    media: {
      media_id: m.media_id,
      organization_id: orgId,
      s3_key: '',
      file_size: 0,
      processing_status: 'completed',
      filename: m.filename ?? '',
      media_type: m.media_type ?? 'other',
      mime_type: m.mime_type ?? '',
      thumbnail_url: m.thumbnail_url,
      preview_url: m.preview_url,
      url: m.url,
      title: m.title,
    } as LinkedMediaItem['media'],
  }));

  const changed = async () => {
    const fresh = await queryClient.fetchQuery({ queryKey: key, queryFn: () => listBibMedia(orgId, target) });
    onChange?.(fresh.count);
  };

  const [finding, setFinding] = useState(false);
  const [coverSaid, setCoverSaid] = useState('');
  const hasCover = (data?.media ?? []).some((m) => m.usage_type === 'cover');
  const canFindCover = target.kind === 'record' && canEdit && !!isbn && !isLoading && !hasCover;
  const findCover = async () => {
    if (target.kind !== 'record') return;
    setFinding(true);
    setCoverSaid('');
    try {
      const found = await findLibraryRecordCover(orgId, target.recordId);
      setCoverSaid(COVER_SAID[found.result] ?? '');
      if (found.result === 'added') await changed();
    } catch (err) {
      setCoverSaid(`No cover could be looked up: ${getFriendlyErrorMessage(err)}`);
    } finally {
      setFinding(false);
    }
  };

  return (
    <>
    {(canFindCover || coverSaid) && (
      <div className="flex flex-wrap items-center gap-3 mb-3">
        {canFindCover && (
          <button
            type="button"
            onClick={() => void findCover()}
            disabled={finding}
            className="px-3 py-1.5 text-sm border border-lichen rounded-lg text-ink hover:bg-lichen/20 disabled:opacity-60 focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2"
          >
            {finding ? 'Looking…' : `Find a cover by ISBN (${isbn})`}
          </button>
        )}
        <span role="status" aria-live="polite" className="text-sm text-ink">{coverSaid}</span>
      </div>
    )}
    <MediaLibraryLinker
      organizationId={orgId}
      linkedMedia={linked}
      isLoading={isLoading}
      isEditing={canEdit}
      hasMediaApp={hasAppAccess('media')}
      showPrimary
      usageTypes={target.kind === 'record' ? RECORD_MEDIA_USAGE_TYPES : ITEM_MEDIA_USAGE_TYPES}
      title={title}
      slideOverTitle={target.kind === 'record' ? 'Link media to this record' : 'Link media to this copy'}
      slideOverSubtitle="Search the media library for covers, pages and photographs"
      headingLevel={headingLevel}
      onLink={async (params) => {
        await linkBibMedia(orgId, target, {
          media_id: params.media_id,
          is_primary: params.is_primary,
          usage_type: params.usage_type || null,
          caption_override: params.caption_override || null,
        });
        await changed();
      }}
      onUnlink={async (mediaId) => {
        await unlinkBibMedia(orgId, target, mediaId);
        await changed();
      }}
      onSetPrimary={async (mediaId) => {
        await setPrimaryBibMedia(orgId, target, mediaId);
        await changed();
      }}
      onUpdateLink={async (mediaId, updates) => {
        // Send only what changed; an absent field is left as it is.
        const body: { caption_override?: string | null; usage_type?: string | null } = {};
        if ('caption_override' in updates) body.caption_override = updates.caption_override || null;
        if ('usage_type' in updates) body.usage_type = updates.usage_type || null;
        await updateBibMedia(orgId, target, mediaId, body);
        await changed();
      }}
    />
    </>
  );
}
