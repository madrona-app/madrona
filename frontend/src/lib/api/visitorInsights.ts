import { apiFetch } from '../apiClient';
import type { InterestKind, VisitorInterest } from '../visitorInterests';

/** An object visitors were curious about — questions asked + times viewed. */
export interface VisitorTopObject {
  entity_id: string;
  title: string | null;
  questions: number;
  views: number;
}

/** Org-scoped visitor curiosity signal (no cost/provider/cross-org data). */
export interface VisitorInsights {
  period_days: number;
  summary: {
    total_questions: number;
    satisfaction: { positive: number; negative: number };
    answered_rate: number | null;
    visitors: number;
    visits: number;
    qr_scan_share: number | null;
  };
  daily: Array<{ date: string; questions: number }>;
  top_objects: VisitorTopObject[];
  top_questions: Array<{ question: string; count: number }>;
  unanswered: Array<{ question: string; count: number }>;
  languages: Array<{ locale: string; visitors: number }>;
}

export function getVisitorInsights(days = 30): Promise<VisitorInsights> {
  return apiFetch<VisitorInsights>(`/guide/insights/visitors?days=${days}`);
}

/** A visitor who ticked "keep me posted". Everyone else is anonymous. */
export interface KeptPostedVisitor {
  visitor_id: string;
  email: string;
  display_name: string | null;
  locale: string | null;
  visit_count: number;
  last_seen_at: string;
  keep_posted_since: string | null;
}

export interface KeptPostedVisitors {
  total: number;
  visitors: Array<KeptPostedVisitor & { highlights: Array<{ kind: InterestKind; label: string }> }>;
}

export function getKeptPostedVisitors(limit: number, offset: number): Promise<KeptPostedVisitors> {
  return apiFetch<KeptPostedVisitors>(`/guide/insights/visitors/kept-posted?limit=${limit}&offset=${offset}`);
}

export function getKeptPostedVisitor(visitorId: string): Promise<KeptPostedVisitor & { interests: VisitorInterest[] }> {
  return apiFetch<KeptPostedVisitor & { interests: VisitorInterest[] }>(`/guide/insights/visitors/kept-posted/${visitorId}`);
}
