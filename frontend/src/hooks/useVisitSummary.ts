/**
 * The visit summary offer and form's state for one museum, in this tab
 * (components: pages/discover/components/GuideVisitTools.tsx).
 */

import { useCallback, useState } from 'react';
import type { AgentMessage } from './useAgentChat';
import { summaryOfferKey } from '../lib/visitorSession';

/** True once the guide has finished at least one answer. */
export function hasAnswer(messages: AgentMessage[]): boolean {
  return messages.some(m => m.role === 'assistant' && !m.isStreaming && !!m.content);
}

/** The summary offer and form's state for one museum, in this tab. */
export function useVisitSummary(orgSlug: string) {
  const [promptOpen, setPromptOpen] = useState(false);
  const [offerAnswered, setOfferAnswered] = useState(() => !!sessionStorage.getItem(summaryOfferKey(orgSlug)));

  const answerOffer = useCallback((answer: 'yes' | 'no' | 'sent') => {
    sessionStorage.setItem(summaryOfferKey(orgSlug), answer);
    setOfferAnswered(true);
  }, [orgSlug]);

  return {
    promptOpen,
    offerAnswered,
    openPrompt: useCallback(() => { answerOffer('yes'); setPromptOpen(true); }, [answerOffer]),
    closePrompt: useCallback(() => setPromptOpen(false), []),
    declineOffer: useCallback(() => answerOffer('no'), [answerOffer]),
    markSent: useCallback(() => answerOffer('sent'), [answerOffer]),
    /** After erasing: offer again, as to a new visitor. */
    reset: useCallback(() => { setOfferAnswered(false); setPromptOpen(false); }, []),
  };
}
