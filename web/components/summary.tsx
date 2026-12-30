import type { ReactNode, Ref } from "react";

export type Stat = { value: string; label: string; tone?: "risk" | "maybe" | "good" };

/** The top panel: the few numbers that matter, and one or two lines. */
export function Summary({ ref, title, stats, children }: { ref?: Ref<HTMLElement>; title: string; stats: Stat[]; children?: ReactNode }) {
  return (
    <section ref={ref} className="summary" aria-label="Summary" aria-live="polite">
      <h2>{title}</h2>
      <dl className="stats">
        {stats.map(({ value, label, tone = "" }) => (
          <div key={label} className={tone}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {children}
    </section>
  );
}
