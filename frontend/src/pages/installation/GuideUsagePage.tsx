import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Sparkles } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import { formatDateShort } from '@/lib/formatters';
import { spaced } from '../../components/activity/actions';
import { EmptyState } from '../../components/ui/EmptyState';
import { Loaded, Page, Panel, Pills, Table } from '../../components/installation/parts';
import { plural } from '../../components/installation/text';
import { GUIDE_TABS } from './tabs';

interface Usage {
  summary: {
    total_requests: number;
    total_errors: number;
    total_input_tokens: number;
    total_output_tokens: number;
    avg_latency_ms: number;
    satisfaction_positive: number;
    satisfaction_negative: number;
  };
  by_org: { organization_id: string; organization_name: string; requests: number; input_tokens: number; output_tokens: number; avg_latency_ms: number }[];
  by_tool: { tool: string; calls: number }[];
  daily: { date: string; requests: number }[];
  top_questions: { question: string; count: number }[];
  retrieval_misses: { question: string | null }[];
}

const PERIODS = [
  { value: 7, label: '7 days' },
  { value: 30, label: '30 days' },
  { value: 90, label: '90 days' },
];

const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });
const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

function Figure({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="card p-4">
      <p className="text-sm text-archive">{label}</p>
      <p className="mt-1 font-serif text-3xl font-semibold tabular-nums text-ink">{value}</p>
      {detail && <p className="mt-1 text-xs text-archive">{detail}</p>}
    </div>
  );
}

/** The days nobody asked anything aren't in the answer, and are days all the same. */
function everyDay(daily: Usage['daily']): Usage['daily'] {
  const asked = new Map(daily.map((d) => [d.date, d.requests]));
  const days: Usage['daily'] = [];
  const last = daily[daily.length - 1].date;
  for (const day = new Date(`${daily[0].date}T00:00:00Z`); ; day.setUTCDate(day.getUTCDate() + 1)) {
    const date = day.toISOString().slice(0, 10);
    days.push({ date, requests: asked.get(date) ?? 0 });
    if (date >= last) return days;
  }
}

function Days({ daily: asked }: { daily: Usage['daily'] }) {
  const daily = everyDay(asked);
  const most = Math.max(...daily.map((d) => d.requests), 1);
  const busiest = daily.find((d) => d.requests === most);
  return (
    <>
      <div
        role="img"
        aria-label={`Questions a day. The most was ${most}${busiest ? `, on ${formatDateShort(`${busiest.date}T12:00:00`)}` : ''}.`}
        className="flex h-28 items-end gap-0.5"
      >
        {daily.map((d) => (
          <div
            key={d.date}
            title={`${formatDateShort(`${d.date}T12:00:00`)}: ${d.requests}`}
            className="max-w-6 flex-1 rounded-t-sm bg-forest/70"
            style={{ height: `${Math.max((d.requests / most) * 100, 2)}%` }}
          />
        ))}
      </div>
      <div className="mt-1 flex justify-between text-xs text-archive">
        <span>{formatDateShort(`${daily[0].date}T12:00:00`)}</span>
        {daily.length > 1 && <span>{formatDateShort(`${daily[daily.length - 1].date}T12:00:00`)}</span>}
      </div>
    </>
  );
}

function List({ items, none }: { items: { text: string; count?: number }[]; none: string }) {
  if (items.length === 0) return <p className="text-sm text-archive">{none}</p>;
  return (
    <ul className="max-h-80 divide-y divide-lichen overflow-y-auto">
      {items.map((item, i) => (
        <li key={i} className="flex items-start justify-between gap-3 py-2 text-sm">
          <span className="min-w-0 break-words">{item.text}</span>
          {item.count !== undefined && <span className="tabular-nums text-archive">{item.count.toLocaleString()}</span>}
        </li>
      ))}
    </ul>
  );
}

export default function GuideUsagePage() {
  const [days, setDays] = useState(30);
  const usage = useQuery({
    queryKey: ['installation', 'guide-usage', days],
    queryFn: ({ signal }) => apiFetch<Usage>(`/admin/guide-analytics?days=${days}`, { signal }),
    placeholderData: keepPreviousData,
  });
  return (
    <Page icon={Sparkles} title="Guide" intro="How much each organization asks Guide, and how it does." tabs={GUIDE_TABS}>
      <div className="mb-4">
        <Pills label="In the last" options={PERIODS} value={days} onChange={setDays} />
      </div>
      <Loaded query={usage} failed="Guide's figures could not be loaded.">
        {({ summary: s, by_org, by_tool, daily, top_questions, retrieval_misses }) => {
          if (s.total_requests === 0) {
            return <EmptyState icon={Sparkles} title="No one has asked Guide anything" description={`Not in the last ${days} days.`} />;
          }
          const rated = s.satisfaction_positive + s.satisfaction_negative;
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Figure label="Questions" value={compact.format(s.total_requests)} detail={s.total_errors ? `${plural(s.total_errors, 'one', 'of them')} failed` : 'None failed'} />
                <Figure
                  label="Tokens"
                  value={compact.format(s.total_input_tokens + s.total_output_tokens)}
                  detail={`${compact.format(s.total_input_tokens)} read, ${compact.format(s.total_output_tokens)} written`}
                />
                <Figure label="Time to answer" value={seconds(s.avg_latency_ms)} detail="On average" />
                <Figure label="Found helpful" value={rated ? `${Math.round((s.satisfaction_positive / rated) * 100)}%` : '–'} detail={rated ? `Of ${plural(rated, 'rating')}` : 'No ratings yet'} />
              </div>
              {daily.length > 0 && <Panel title="Questions a day"><Days daily={daily} /></Panel>}
              <Table
                caption="By organization"
                columns={[
                  { label: 'Organization' },
                  { label: 'Questions', right: true },
                  { label: 'Tokens read', right: true },
                  { label: 'Tokens written', right: true },
                  { label: 'Time to answer', right: true },
                ]}
              >
                {by_org.map((o) => (
                  <tr key={o.organization_id}>
                    <td className="font-medium text-ink">{o.organization_name}</td>
                    <td className="text-right tabular-nums">{o.requests.toLocaleString()}</td>
                    <td className="text-right tabular-nums">{o.input_tokens.toLocaleString()}</td>
                    <td className="text-right tabular-nums">{o.output_tokens.toLocaleString()}</td>
                    <td className="text-right tabular-nums">{seconds(o.avg_latency_ms)}</td>
                  </tr>
                ))}
              </Table>
              <p className="text-xs text-archive">Your AI provider bills by the token, and its own site has what it came to.</p>
              <div className="grid gap-4 lg:grid-cols-3">
                <Panel title="Asked most">
                  <List items={top_questions.map((q) => ({ text: q.question, count: q.count }))} none="Nothing yet." />
                </Panel>
                <Panel title="Asked, and nothing found">
                  <List items={retrieval_misses.filter((m) => m.question).map((m) => ({ text: m.question as string }))} none="None." />
                </Panel>
                <Panel title="What it looked things up with">
                  <List items={by_tool.map((t) => ({ text: spaced(t.tool), count: t.calls }))} none="Nothing yet." />
                </Panel>
              </div>
            </div>
          );
        }}
      </Loaded>
    </Page>
  );
}
