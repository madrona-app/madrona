import { useQuery, useQueryClient } from '@tanstack/react-query';
import { MediaLibraryLinker, type LinkedMediaItem } from '../collections/MediaLibraryLinker';
import {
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
  /** Names what the media belongs to, for headings ("Media for item T0001"). */
  title: string;
  /** Called after any change, with the new number of linked files. */
  onChange?: (count: number) => void;
  /** Level of the media list's heading, under the section that holds it. */
  headingLevel?: 2 | 3 | 4;
}

const libraryMediaKey = (orgId: string, target: BibMediaTarget) =>
  ['library-media', orgId, target.kind, target.kind === 'record' ? target.recordId : target.itemId];

/**
 * Media on a library record (covers, title pages, digitized pages) or on one
 * item (its binding, a bookplate, an inscription). The same media linker
 * every app uses; files come from the Media app's library.
 */
export function LibraryMedia({ orgId, target, canEdit, title, onChange, headingLevel = 3 }: Props) {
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

  return (
    <MediaLibraryLinker
      organizationId={orgId}
      linkedMedia={linked}
      isLoading={isLoading}
      isEditing={canEdit}
      hasMediaApp={hasAppAccess('media')}
      showPrimary
      usageTypes={target.kind === 'record' ? RECORD_MEDIA_USAGE_TYPES : ITEM_MEDIA_USAGE_TYPES}
      title={title}
      slideOverTitle={target.kind === 'record' ? 'Link media to this record' : 'Link media to this item'}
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
  );
}
