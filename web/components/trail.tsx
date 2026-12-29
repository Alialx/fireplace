import { Flame, type FlameKind, Hearth } from "@/components/flame";
import type { RepairRun } from "@/lib/recordings";

export type Stage = "test" | "repair" | "check" | "result" | "pull";
export type Step = { stage: Stage; repair: number };

const MIDDLE = 31; // of a flame, from the top of its row
const RESULTS = { chosen: "Chosen", passed: "Not chosen", rejected: "Rejected" };

/** The order the run happened in: one test, each repair and its check, the choice, then the pull request. */
export function stepsOf(run: RepairRun): Step[] {
  const chosen = run.repairs.findIndex((repair) => repair.status === "chosen");
  return [
    { stage: "test", repair: Math.max(chosen, 0) },
    ...run.repairs.flatMap((_, repair): Step[] => [{ stage: "repair", repair }, { stage: "check", repair }]),
    { stage: "result", repair: Math.max(chosen, 0) },
    ...(chosen < 0 ? [] : [{ stage: "pull", repair: chosen } as const]),
  ];
}

export function nameOf({ stage, repair }: Step): string {
  if (stage === "test") return "Test Sprite";
  if (stage === "result") return "The decision";
  if (stage === "pull") return "Orchestrator";
  return `${stage === "repair" ? "Repair" : "Check"} Sprite ${repair + 1}`;
}

type Props = { run: RepairRun; step: Step; onStep: (step: Step) => void };

/** The Sprites of a run, from left to right, with a row for each repair. */
export function Trail({ run, step, onStep }: Props) {
  const ROW = run.repairs.length > 2 ? 59 : 84;
  const height = run.repairs.length * ROW;
  const middle = run.repairs.length > 2 ? 22 : MIDDLE;
  const start = height / 2 - ROW / 2 + middle;
  const flame = (at: Step, kind: FlameKind | "orchestrator", label: string, column: number, top: number) => {
    const current = at.stage === step.stage && (at.stage === "test" || at.repair === step.repair);
    return (
      <button
        key={`${at.stage}-${at.repair}`}
        type="button"
        className="stop"
        style={{ left: `${column * 20}%`, top }}
        aria-pressed={current}
        aria-label={at.stage === "result" ? `Repair ${at.repair + 1}: ${label}` : nameOf(at)}
        onClick={() => onStep(at)}
      >
        {kind === "orchestrator" ? <Hearth /> : <Flame kind={kind} />}
        <span>{label}</span>
      </button>
    );
  };

  return (
    <div className={run.repairs.length > 2 ? "trail tight" : "trail"} style={{ height }} role="group" aria-label="Sprites used in this run">
      <svg viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" aria-hidden="true">
        {run.repairs.map((repair, index) => {
          const y = index * ROW + middle;
          return (
            <path
              key={repair.strategy}
              className={step.stage === "test" || index === step.repair ? "lit" : undefined}
              d={`M10 ${start} C20 ${start} 20 ${y} 30 ${y} H${repair.status === "chosen" ? 90 : 70}`}
            />
          );
        })}
      </svg>
      {flame({ stage: "test", repair: 0 }, "test", "Test", 0, height / 2 - ROW / 2)}
      {run.repairs.flatMap((repair, index) => [
        flame({ stage: "repair", repair: index }, "repair", `Repair ${index + 1}`, 1, index * ROW),
        flame({ stage: "check", repair: index }, repair.status === "rejected" ? "rejected" : "check", `Check ${index + 1}`, 2, index * ROW),
        flame({ stage: "result", repair: index }, repair.status, RESULTS[repair.status], 3, index * ROW),
        ...(repair.status === "chosen" ? [flame({ stage: "pull", repair: index }, "orchestrator", "PR", 4, index * ROW)] : []),
      ])}
    </div>
  );
}
