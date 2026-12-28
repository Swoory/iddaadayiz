import type { LastFiveAggregate } from '../lib/types';

interface FormPillsProps {
  agg?: LastFiveAggregate | null;
  compact?: boolean;
}

export function FormPills({ agg, compact = false }: FormPillsProps) {
  const rows = agg?.matches ?? [];
  if (rows.length === 0) {
    return <span className="text-xs text-[#85858b]">—</span>;
  }

  return (
    <span className="inline-flex items-center gap-1" aria-label="Son 5 maç formu">
      {rows.slice(0, 5).map((r, i) => {
        const res = r.goals_for > r.goals_against ? 'G' : r.goals_for === r.goals_against ? 'B' : 'M';
        const tone =
          res === 'G'
            ? 'border-[#4cc38a]/35 bg-[#4cc38a]/12 text-[#4cc38a]'
            : res === 'M'
              ? 'border-[#e5484d]/35 bg-[#e5484d]/12 text-[#f08c90]'
              : 'border-white/[0.12] bg-white/[0.05] text-[#a1a1a6]';
        return (
          <span
            key={`${r.kickoff_utc}-${i}`}
            title={`${r.opponent} (${r.ft_score})`}
            className={`inline-grid place-items-center rounded border font-mono font-semibold ${tone} ${
              compact ? 'h-5 w-5 text-[10px]' : 'h-6 w-6 text-[11px]'
            }`}
          >
            {res}
          </span>
        );
      })}
    </span>
  );
}
