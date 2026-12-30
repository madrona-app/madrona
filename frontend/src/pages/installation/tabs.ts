import type { Tab } from '../../components/installation/parts';

export const ORGANIZATIONS_TABS: Tab[] = [
  { to: '/organizations', label: 'Organizations', end: true },
  { to: '/organizations/set-up', label: 'Being set up' },
];

export const ACTIVITY_TABS: Tab[] = [
  { to: '/activity', label: 'People', end: true },
  { to: '/activity/organizations', label: 'Organizations' },
  { to: '/activity/email', label: 'Email' },
];

export const GUIDE_TABS: Tab[] = [
  { to: '/guide', label: 'Usage', end: true },
  { to: '/guide/instructions', label: 'Instructions' },
];
