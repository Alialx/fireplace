"use client";

import { type ReactNode, useRef, useState } from "react";
import { AgentLink } from "@/components/agent-link";
import { Points, sentences, Words } from "@/components/points";
import { Summary } from "@/components/summary";
import { Recorded } from "@/components/recorded";
import { nameOf, type Step, stepsOf, Trail } from "@/components/trail";
import { useRepository } from "@/components/use-repository";
import type { DiffFile, RepairRun } from "@/lib/recordings";

const STATUS = { chosen: "Chosen", passed: "Not chosen", rejected: "Rejected" };
const SIGNS = { added: "+", removed: "−", same: " ", gap: "" };
const count = (total: number, word: string) => `${total} ${word}${total === 1 ? "" : "s"}`;

export function RepairsView({ runs }: { runs: RepairRun[] }) {
  const repository = useRepository();
  const run = runs.find((each) => each.repository === repository)!;
  const steps = stepsOf(run);
  const notes = useRef<HTMLElement>(null);
  const [chosen, setStep] = useState<Step>();
  const step = chosen && chosen.repair < run.repairs.length ? chosen : steps[0];
  const repair = run.repairs[step.repair];
  const next = steps[steps.findIndex(({ stage, repair }) => stage === step.stage && repair === step.repair) + 1];

  function goTo(to: Step) {
    setStep(to);
    notes.current?.scrollTo({ top: 0 });
  }

  return (
    <div className="explorer">
      <div className="intro">
        <p>Follow the Sprites to see how Fireplace repaired the code.</p>
        <Recorded map={run} />
      </div>
      <div className="changes small-only" role="group" aria-label="Repairs">
        {run.repairs.map((each, index) => (
          <button key={each.strategy} type="button" aria-pressed={each === repair} onClick={() => goTo({ stage: "repair", repair: index })}>
            {each.strategy} <span className="tag">{STATUS[each.status]}</span>
          </button>
        ))}
      </div>
      <div className="split">
        <div className="map">
          <ul className="legend">
            <li className="name">Repair {step.repair + 1}: {repair.strategy}</li>
            <li className="added">{count(repair.added, "line")} added</li>
            <li className="removed">{count(repair.removed, "line")} removed</li>
          </ul>
          <div key={repair.strategy} className="diff" role="region" aria-label="Code changes" tabIndex={0}>
            {repair.files.map((file) => <Diff key={file.path} file={file} />)}
          </div>
        </div>
        <div className="notes">
          <RepairSummary run={run} />
        <section ref={notes} className="details" aria-label="Workflow">
          <h2>Workflow</h2>
          <Trail run={run} step={step} onStep={goTo} />
          <div className="step">
            <h3 aria-live="polite">{nameOf(step)}</h3>
            <button type="button" className="next" onClick={() => goTo(next ?? steps[0])}>
              {next ? `Next: ${nameOf(next)} →` : "Start again"}
            </button>
          </div>
          <Notes run={run} step={step} />
          <p className="file">Each flame is a Sprite: a separate computer on <a href="https://fly.io">Fly.io</a>, deleted after its job. <AgentLink id="repair">Meet the agents</AgentLink></p>
        </section>
        </div>
      </div>
    </div>
  );
}

function Diff({ file }: { file: DiffFile }) {
  return (
    <>
      <h2>{file.path}{file.isNew && <small> new file</small>}</h2>
      <div className="lines">
        <table>
          <tbody>
            {file.lines.map((line, index) => (
              <tr key={index} className={line.kind}>
                <td>{line.number ?? "⋯"}</td>
                <td>{SIGNS[line.kind]}</td>
                <td>{line.text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

/** The repair Fireplace chose, whichever one is open below. */
function RepairSummary({ run }: { run: RepairRun }) {
  const repair = run.repairs.find((each) => each.status === "chosen");
  if (!repair) {
    return <Summary title="No repair chosen" stats={[{ value: `${run.repairs.length}`, label: "repairs tried", tone: "risk" }]} />;
  }
  const passed = repair.checks.filter((check) => check.passed).length;
  return (
    <Summary
      title="Repair chosen"
      stats={[
        { value: `${passed}/${repair.checks.length}`, label: "checks passed", tone: "good" },
        { value: `+${repair.added} −${repair.removed}`, label: "lines changed" },
        { value: run.pullRequest ? "Opened" : "None", label: run.pullRequest ? "pull request" : "PR, practice run", tone: run.pullRequest ? "good" : "maybe" },
      ]}
    >
      <p className="strategy">{repair.strategy}</p>
      <p><strong>Why:</strong> {repair.reason}</p>
      <p><strong>The agent:</strong> <Words text={sentences(repair.explanation)[0]} /></p>
      {run.pullRequest && <p><a href={run.pullRequest}>See the pull request on GitHub</a></p>}
    </Summary>
  );
}

function Notes({ run, step }: { run: RepairRun; step: Step }) {
  const repair = run.repairs[step.repair];
  if (step.stage === "test") {
    const failed = run.failedTests.length;
    return (
      <>
        <p>
          Fireplace copied the repository here and ran its tests with the new API&apos;s responses.{" "}
          {failed === 1 ? "One test" : `${failed} tests`} failed:
        </p>
        <ul>{run.failedTests.map((test) => <li key={test}><code>{test}</code></li>)}</ul>
        <Decision>The change breaks this code, so repair it.</Decision>
        <p>
          It then saved this copy, so every Sprite after it starts from the same place.
          {run.lessons > 0 && ` Fireplace also found ${count(run.lessons, "similar repair")} in its memory.`} It tried{" "}
          {count(run.repairs.length, "repair")}.
        </p>
      </>
    );
  }
  if (step.stage === "repair") {
    return (
      <>
        <p className="strategy">{repair.strategy}</p>
        {repair.lesson && (
          <>
            <h4>Built on an earlier repair</h4>
            <p>{repair.lesson}</p>
          </>
        )}
        <h4>In the agent&apos;s words</h4>
        <Points text={repair.explanation} />
      </>
    );
  }
  if (step.stage === "check") {
    return (
      <>
        <ul className="checks">
          {repair.checks.map((check) => (
            <li key={check.name} className={check.passed ? "pass" : "fail"}>
              {check.name}<span className="hidden">: {check.passed ? "passed" : "failed"}</span>
            </li>
          ))}
        </ul>
        {repair.problems.length > 0 && (
          <>
            <h4>Problems</h4>
            <ul>{repair.problems.map((problem) => <li key={problem}>{problem}</li>)}</ul>
          </>
        )}
        <Decision status={repair.status === "rejected" ? "rejected" : "chosen"}>
          {repair.status === "rejected" ? "Reject this repair." : "This repair can be used."}
        </Decision>
      </>
    );
  }
  if (step.stage === "pull") {
    return (
      <>
        {run.pullRequest ? (
          <Decision status="chosen">
            Open a pull request with the chosen repair. <a href={run.pullRequest}>See it on GitHub</a>.
          </Decision>
        ) : (
          <Decision status="maybe">
            No pull request this time. This was a practice run on a folder, not on a GitHub repository.
          </Decision>
        )}
        <p>The <AgentLink id="orchestrator">Orchestrator</AgentLink> stays in Fireplace&apos;s home Sprite. It:</p>
        <ul className="points">
          <li>creates each Sprite and deletes it afterwards</li>
          <li>chooses the repair</li>
          <li>opens a pull request with the API change, the affected code, the repair and its checks</li>
          <li>never merges, so a person always decides</li>
        </ul>
      </>
    );
  }
  return (
    <>
      <p className="strategy">{repair.strategy}</p>
      <Decision status={repair.status}>{STATUS[repair.status]}. {repair.verdict}</Decision>
      <h4>How Fireplace chooses</h4>
      <ol>
        <li>The repair must pass every check.</li>
        <li>One that still works with the old API format comes first.</li>
        <li>Then the smallest code change wins.</li>
      </ol>
    </>
  );
}

function Decision({ status = "", children }: { status?: string; children: ReactNode }) {
  return <p className={`note ${status}`}><strong>Decision:</strong> {children}</p>;
}
