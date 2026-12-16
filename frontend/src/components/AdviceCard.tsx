type AdviceBasis = {
  source: "quiz" | "decision";
  text: string;
  evidence: string[];
};

type AdviceCardProps = {
  advice: {
    pattern: string;
    tension: string;
    options: string[];
    ranked_options?: {
      option: string;
      rank: number;
      justification: string;
    }[];
    basis?: AdviceBasis[];
  };
};

/**
 * The advice, and the words it was built from. The second half is the point:
 * a ranking nobody can trace back to their own evidence is just an opinion.
 */
export default function AdviceCard({ advice }: AdviceCardProps) {
  const basis = advice.basis ?? [];
  const fromStub = /stub advisor|no model call/i.test(advice.pattern);
  const ordered = [...(advice.ranked_options ?? [])].sort((a, b) => a.rank - b.rank);

  return (
    <div className="dm-fade-in space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <p className="dm-eyebrow">Advice</p>

        {fromStub && (
          <span className="rounded-full border border-amber-300/70 bg-amber-100 px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide text-amber-900 dark:border-amber-400/40 dark:bg-amber-500/20 dark:text-amber-100">
            Development stub, no model call
          </span>
        )}
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <section className="rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface)] p-5">
          <h3 className="dm-eyebrow mb-2">What I'm noticing</h3>
          <p className="whitespace-pre-wrap text-sm leading-7 text-[var(--dm-ink)]">{advice.pattern}</p>
        </section>

        <section className="rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface)] p-5">
          <h3 className="dm-eyebrow mb-2">The tension</h3>
          <p className="whitespace-pre-wrap text-sm leading-7 text-[var(--dm-ink)]">{advice.tension}</p>
        </section>
      </div>

      <section className="rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface)] p-5">
        <h3 className="dm-eyebrow mb-1">What this rests on</h3>
        <p className="mb-3 text-xs leading-6 text-[var(--dm-ink-2)]">
          Your own words, the ones the ranking was built from.
        </p>

        {basis.length === 0 ? (
          <p className="text-sm text-[var(--dm-ink-2)]">
            The advisor did not report the evidence behind this ranking.
          </p>
        ) : (
          <div className="space-y-3">
            {basis.map((item, index) => (
              <article
                className="rounded-xl border border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-4"
                key={`${item.source}-${index}`}
              >
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <span className="rounded-full bg-[var(--dm-chip)] px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-[var(--dm-accent)]">
                    {item.source === "quiz" ? "Reflection" : "Approved decision"}
                  </span>

                  <span className="text-xs font-semibold text-[var(--dm-ink)]">
                    {item.text}
                  </span>
                </div>

                <ul className="space-y-1.5">
                  {item.evidence.map((quote, quoteIndex) => (
                    <li
                      className="border-l-2 border-[var(--dm-line)] pl-3 text-sm leading-6 text-[var(--dm-ink-2)]"
                      key={quoteIndex}
                    >
                      {quote}
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        )}
      </section>

      {ordered.length > 0 && (
      <section className="rounded-2xl border border-[var(--dm-line)] bg-[var(--dm-surface)] p-5">
        <h3 className="dm-eyebrow mb-3">The options it weighed</h3>

        <ul className="space-y-2">
          {ordered.map((item) => (
            <li
              className="flex items-start gap-3 rounded-xl border border-[var(--dm-line)] bg-[var(--dm-surface-2)] p-3"
              key={item.option}
            >
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[var(--dm-chip)] text-xs font-bold text-[var(--dm-accent)]">
                {item.rank}
              </span>

              <div className="min-w-0">
                <p className="text-sm font-semibold text-[var(--dm-ink)]">
                  {item.option}
                </p>
                <p className="mt-1 text-sm leading-6 text-[var(--dm-ink-2)]">
                  {item.justification}
                </p>
              </div>
            </li>
          ))}
        </ul>
      </section>
      )}
    </div>
  );
}
