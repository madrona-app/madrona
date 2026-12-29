import type { ServiceStatus } from './api';
import type { Tone } from '../../components/installation/parts';

/** What each part of the server is for, by the name /api/admin/server-status gives it. */
export const SERVICES: { key: string; label: string; purpose: string }[] = [
  { key: 'database', label: 'Database', purpose: 'Every record' },
  { key: 'redis', label: 'Redis', purpose: 'The queue of background jobs, and answers kept to be quicker' },
  { key: 'celery', label: 'Background jobs', purpose: 'Imports, reports, notices and nightly work' },
  { key: 'opensearch', label: 'Search', purpose: 'Lists and search in every app' },
  { key: 'storage', label: 'File storage', purpose: 'Images, documents and other media' },
  { key: 'email', label: 'Email', purpose: 'Invitations, notices and password resets' },
  { key: 'ollama', label: 'Local AI models', purpose: 'Guide and search by meaning, when they run on this server' },
];

const STATES: Record<string, { label: string; tone: Tone }> = {
  healthy: { label: 'Working', tone: 'good' },
  configured: { label: 'Set up', tone: 'good' },
  disabled: { label: 'Off', tone: 'plain' },
  yellow: { label: 'Partly working', tone: 'warning' },
  degraded: { label: 'Partly working', tone: 'bad' },
  no_workers: { label: 'None running', tone: 'bad' },
  unavailable: { label: 'Not answering', tone: 'bad' },
};

export function serviceState(key: string, service: ServiceStatus): { label: string; tone: Tone } {
  if (key === 'email' && service.status === 'unavailable') return { label: 'No mail server set', tone: 'bad' };
  return STATES[service.status] ?? { label: service.status, tone: 'warning' };
}

/** The one or two figures about it that say something. */
export function serviceDetail(key: string, service: ServiceStatus): string | null {
  const d = service.details ?? {};
  switch (key) {
    case 'celery': {
      const n = Number(d.worker_count ?? 0);
      return n ? `${n} ${n === 1 ? 'worker' : 'workers'}` : null;
    }
    case 'opensearch':
      return service.status === 'yellow' || service.status === 'degraded'
        ? `${d.unassigned_shards ?? 'Some'} parts of the index have nowhere to go`
        : null;
    case 'storage':
      return d.region ? `Region ${d.region}` : null;
    case 'email':
      return d.provider ? `Sent by ${d.provider === 'smtp' ? 'SMTP' : d.provider === 'ses' ? 'Amazon SES' : String(d.provider)}` : null;
    case 'ollama':
      return Array.isArray(d.loaded_models) ? d.loaded_models.join(', ') || 'No models downloaded' : null;
    default:
      return null;
  }
}

export const FEATURES: { key: string; label: string }[] = [
  { key: 'agent', label: 'Guide' },
  { key: 'opensearch', label: 'Search' },
  { key: 'semantic_search', label: 'Search by meaning' },
  { key: 'clip', label: 'Finding images by what they show' },
  { key: 'ocr', label: 'Reading text in images' },
  { key: 'whisper', label: 'Transcribing audio and video' },
  { key: 'tus', label: 'Uploads that resume' },
  { key: 'unoserver', label: 'Office document previews' },
];
