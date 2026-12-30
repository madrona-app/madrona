import type { Tone } from '../../components/installation/parts';
import { spaced } from '../../components/activity/actions';

/** The steps of creating an organization (backend/app/services/provisioning_service.py), in words. */
const STEPS: Record<string, string> = {
  validate_input: 'Check what was asked for',
  create_organization: 'Create the organization',
  enable_applications: 'Turn on its apps',
  seed_media_config: 'Tags and templates for media',
  create_admin_user: 'Add its first administrator',
  create_cognito_user: 'Add them to the sign-in service',
  send_welcome_email: 'Send the invitation',
  seed_reference_data: 'Sample departments, locations and contacts',
  seed_collections_met: 'Sample objects: The Metropolitan Museum of Art',
  seed_collections_smithsonian: 'Sample objects: Smithsonian',
  seed_collections_rijks: 'Sample objects: Rijksmuseum',
  seed_procedures_acquisitions: 'Sample acquisitions',
  seed_procedures_loans: 'Sample loans',
  seed_procedures_exhibitions: 'Sample exhibitions',
  seed_procedures_conservation: 'Sample conservation treatments',
  seed_procedures_condition_reports: 'Sample condition reports',
  seed_library: 'Sample library',
  seed_interlibrary_loan: 'Sample interlibrary loans',
  index_search: 'Build search',
  activate_organization: 'Open it',
};

export function stepLabel(step: string): string {
  return STEPS[step] ?? spaced(step);
}

export function jobState(job: { status: string; error_step: string | null }): { label: string; tone: Tone } {
  switch (job.status) {
    case 'completed':
      return { label: 'Finished', tone: 'good' };
    case 'failed':
      return job.error_step === 'cancelled' ? { label: 'Cancelled', tone: 'plain' } : { label: 'Stopped by a problem', tone: 'bad' };
    case 'running':
      return { label: 'Under way', tone: 'info' };
    default:
      return { label: 'Waiting to start', tone: 'plain' };
  }
}
