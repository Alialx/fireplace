"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { type ReactNode, useState } from "react";
import type { AgentId } from "@/components/agent-link";
import { Flame, type FlameKind, Hearth, HomeAgent } from "@/components/flame";
import { JobQueue } from "@/components/job-queue";
import { Recorded } from "@/components/recorded";
import { Summary } from "@/components/summary";
import { useNotes } from "@/components/use-notes";
import { useRepository } from "@/components/use-repository";
import type { RepairRun, Repository } from "@/lib/recordings";

type Agent = { id: AgentId; name: string; job: string; does: string[]; page: { href: string; name: string } };

const DEPENDENCIES = { href: "/dependencies", name: "Dependency Explorer" };
const IMPACT = { href: "/impact", name: "Change Impact" };
const REPAIRS = { href: "/repairs", name: "Repair History" };

/** In the order they work. The orchestrator starts and ends each run. */
const AGENTS: Agent[] = [
  {
    id: "orchestrator", name: "Orchestrator", job: "Runs the team", page: REPAIRS,
    does: ["Calls each agent and checks what it returns", "Creates the temporary Sprites and deletes them", "Chooses the repair and opens the pull request", "Never merges, so a person always decides"],
  },
  {
    id: "cartographer", name: "Cartographer", job: "Maps the code", page: DEPENDENCIES,
    does: ["Reads the repository without running it", "Links each function to the API endpoints and fields it uses"],
  },
  {
    id: "sentinel", name: "Sentinel", job: "Spots API changes", page: IMPACT,
    does: ["Compares the old and new versions of an API's specification", "Marks which changes could break code"],
  },
  {
    id: "simulator", name: "Simulator", job: "Plays the new API", page: IMPACT,
    does: ["Answers the code with the new API's responses", "Shows which tests really break, before anyone changes code"],
  },
  {
    id: "researcher", name: "Researcher", job: "Plans the repairs", page: REPAIRS,
    does: ["Gets similar repairs from Fireplace's memory in Pinecone", "Asks Claude for up to three different ways to repair the code"],
  },
  {
    id: "repair", name: "Repair agents", job: "Try one fix each", page: REPAIRS,
    does: ["Each gets one plan and its own copy of the repository", "Claude edits the code and runs the tests there", "Claude's key stays outside the temporary Sprite"],
  },
  {
    id: "verifier", name: "Verifier", job: "Checks every fix", page: REPAIRS,
    does: ["Tests each fix in a new Sprite that no repair agent has used", "Follows fixed rules, without AI", "Rejects a fix that weakens the tests"],
  },
];
const TEMPORARY: Partial<Record<AgentId, FlameKind>> = { simulator: "test", repair: "repair", verifier: "check" };
const count = (total: number, word: string) => `${total} ${word}${total === 1 ? "" : "s"}`;

export function AgentsView({ repositories, runs }: { repositories: Repository[]; runs: RepairRun[] }) {
  const name = useRepository();
  const repository = repositories.find((each) => each.name === name)!;
  const run = runs.find((each) => each.repository === name)!;
  const linked = useSearchParams().get("agent");
  const [chosen, setChosen] = useState<AgentId>();
  const { notes, show } = useNotes();
  const at = Math.max(0, AGENTS.findIndex(({ id }) => id === (chosen ?? linked)));
  const agent = AGENTS[at];
  const next = AGENTS[at + 1];
  const temporary = TEMPORARY[agent.id];
  const select = (id: AgentId) => { setChosen(id); show(); };
  const sprites = { simulator: 1, repair: run.repairs.length, verifier: run.repairs.length } as Record<AgentId, number>;

  const button = ({ id, name, job }: Agent) => {
    const kind = TEMPORARY[id];
    return (
      <button key={id} type="button" className="agent" aria-pressed={id === agent.id} onClick={() => select(id)}>
        {kind ? (
          <span className="flames">{Array.from({ length: sprites[id] }, (_, index) => <Flame key={index} kind={kind} />)}</span>
        ) : id === "orchestrator" ? <Hearth /> : <HomeAgent kind={id as "cartographer" | "sentinel" | "researcher"} />}
        <span>{name}</span>
        <small>{job}</small>
      </button>
    );
  };

  return (
    <div className="explorer">
      <div className="intro">
        <p>Select an agent to see what it does.</p>
        <Recorded map={run} />
      </div>
      <div className="split">
        <div className="map homes">
          <section className="sprite-home" aria-label="Home Sprite">
            <h2>Home Sprite</h2>
            <p>Always kept. Fireplace and its database live here.</p>
            <div className="team">{AGENTS.filter(({ id }) => !TEMPORARY[id]).map(button)}</div>
          </section>
          <div className="creates">creates and deletes</div>
          <section className="sprite-home temporary" aria-label="Temporary Sprites">
            <h2>Temporary Sprites</h2>
            <p>One flame is one Sprite, deleted after its job. The repository&apos;s code only runs here.</p>
            <div className="team">{AGENTS.filter(({ id }) => TEMPORARY[id]).map(button)}</div>
          </section>
          <JobQueue />
        </div>
        <div className="notes">
          <Summary
            title="Seven agents, one team"
            stats={[
              { value: `${1 + 2 * run.repairs.length}`, label: "temporary Sprites used" },
              { value: `${run.seconds} s`, label: "for the whole run" },
              { value: run.model, label: "current model" },
            ]}
          >
            <p>A Sprite is a separate computer on <a href="https://fly.io">Fly.io</a>. If a fix goes wrong in one, nothing else is touched.</p>
          </Summary>
          <section ref={notes} className="details" aria-live="polite" aria-label="Agent">
            <div className="step">
              <h2>{agent.name}</h2>
              <button type="button" className="next" onClick={() => select((next ?? AGENTS[0]).id)}>
                {next ? `Next: ${next.name} →` : "Start again"}
              </button>
            </div>
            <span className={temporary ? "where temporary" : "where"}>
              {temporary ? (sprites[agent.id] === 1 ? "In a temporary Sprite" : "A temporary Sprite for each fix") : "In the home Sprite"}
            </span>
            <ul className="points">{agent.does.map((each) => <li key={each}>{each}</li>)}</ul>
            <h3>In this run</h3>
            <Example id={agent.id} repository={repository} run={run} />
            <p><Link href={`${agent.page.href}?repo=${name}`}>See it in {agent.page.name}</Link></p>
          </section>
        </div>
      </div>
    </div>
  );
}

/** What an agent did in the recorded run. */
function Example({ id, repository, run }: { id: AgentId; repository: Repository; run: RepairRun }): ReactNode {
  const { map } = repository;
  const chosen = run.repairs.find((repair) => repair.status === "chosen");
  const rejected = run.repairs.filter((repair) => repair.status === "rejected");
  const searched = map.items.filter((item) => item.bySearch);
  switch (id) {
    case "orchestrator":
      return (
        <p>
          It created {count(1 + 2 * run.repairs.length, "Sprite")}
          {chosen && <> and chose “{chosen.strategy}”</>}.{" "}
          {run.pullRequest ? <>Then it <a href={run.pullRequest}>opened a pull request</a>.</> : "This was a practice run, so it opened no pull request."}
        </p>
      );
    case "cartographer":
      return (
        <p>
          It read {count(repository.functions, "function")} and linked{" "}
          {map.items.filter((item) => item.kind === "function" && item.linked).length} of them to the {map.api} API, which changed.
        </p>
      );
    case "sentinel":
      return (
        <>
          <p>It found {count(map.changes.length, "breaking change")} in <code>{map.changes[0].operation}</code>:</p>
          <ul className="points">{map.changes.map((change) => <li key={change.title}>{change.title}</li>)}</ul>
        </>
      );
    case "simulator":
      return <p>{run.failedTests.length} of {map.totalTests} tests failed with the new API, so the code needed a repair.</p>;
    case "researcher":
      return (
        <>
          <p>
            It used {count(run.lessons, "earlier repair")} from Pinecone and planned {count(run.repairs.length, "repair")}.
          </p>
          {searched.length > 0 && (
            <p>Pinecone also found {searched.map((item) => <code key={item.id}>{item.name}</code>)}, which the map had not linked to the API.</p>
          )}
        </>
      );
    case "repair":
      return <ul className="points">{run.repairs.map((repair) => <li key={repair.strategy}>{repair.strategy}</li>)}</ul>;
    case "verifier":
      return (
        <>
          <p>{run.repairs.length - rejected.length} of {run.repairs.length} fixes passed.</p>
          {rejected.map((repair) => (
            <p key={repair.strategy} className="note rejected"><strong>Rejected:</strong> “{repair.strategy}”, because {repair.problems.join(", ")}.</p>
          ))}
        </>
      );
  }
}
