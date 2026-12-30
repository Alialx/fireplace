"use client";

import { type Ref, useCallback, useMemo, useState } from "react";
import { AgentLink } from "@/components/agent-link";
import { Details } from "@/components/details";
import { IntegrationGraph, type Mark, MoveHint } from "@/components/integration-graph";
import { Summary } from "@/components/summary";
import { Recorded } from "@/components/recorded";
import { useNotes } from "@/components/use-notes";
import { useRepository } from "@/components/use-repository";
import type { Change, Impact, RepositoryMap } from "@/lib/recordings";

const isCertain = ({ reason }: Impact) => reason === "reads" || reason === "relies";

const REASONS: Record<Impact["reason"], (field: string) => string> = {
  reads: (field) => `Reads ${field}, which changed.`,
  relies: () => "Relies on a function that reads the changed field.",
  calls: (field) => `Calls the endpoint that changed. Fireplace did not see it read ${field}, so it may be fine.`,
  "relies-on-call": (field) => `Relies on a function that calls the endpoint. Fireplace did not see either read ${field}, so it may be fine.`,
  search:
    () => "Found by search, not by the map. The search covered every change in this run together, so it does not say which one matters here.",
};

const allOf = (changes: Change[]) => (changes.length === 2 ? "Both" : `All ${changes.length}`);

export function ImpactView({ maps }: { maps: RepositoryMap[] }) {
  const repository = useRepository();
  const map = maps.find((each) => each.repository === repository)!;
  const [number, setNumber] = useState(0);
  const [chosen, setChosen] = useState<string>();
  const { notes, show } = useNotes();
  const { notes: summary, show: showSummary } = useNotes();
  const onSelect = useCallback((id: string) => { setChosen(id); show(); }, [show]);
  const change = map.changes[number] ?? map.changes[0];
  const marks = useMemo(() => {
    const all = new Map<string, Mark>(change.affected.map((each) => [each.id, isCertain(each) ? "affected" : "maybe"]));
    return all.set(change.changedId, "changed");
  }, [change]);
  const item = map.items.find((each) => each.id === chosen);
  const affected = change.affected.filter(isCertain);
  const maybe = change.affected.length - affected.length;
  const failed = map.failedTests.length;
  const impact = change.affected.find((each) => each.id === chosen);

  return (
    <div className="explorer">
      <div className="intro">
        <p>Select an API change to see the code it affects. <MoveHint /></p>
        <Recorded map={map} />
      </div>
      <div className="split">
        <div className="map">
          <ul className="legend" aria-hidden="true">
            <li className="changed">Changed</li>
            <li className="affected">Affected</li>
            <li className="maybe">Might be affected</li>
            <li className="unmarked">Not affected</li>
          </ul>
          <IntegrationGraph map={map} selected={item?.id} marks={marks} onSelect={onSelect} />
        </div>
        <div className="notes">
          <Summary
            ref={summary}
            title={change.title}
            stats={[
              { value: `${affected.length}`, label: affected.length === 1 ? "function affected" : "functions affected", tone: affected.length ? "risk" : "good" },
              { value: `${maybe}`, label: "might be affected", tone: maybe ? "maybe" : "good" },
              { value: `${failed}/${map.totalTests}`, label: "tests failed", tone: failed ? "risk" : "good" },
            ]}
          >
            {affected.length > 0 && (
              <ul className="chips" aria-label="Affected functions">
                {affected.map(({ id }) => (
                  <li key={id}><button type="button" onClick={() => onSelect(id)}>{map.items.find((each) => each.id === id)!.name}</button></li>
                ))}
              </ul>
            )}
            <p className="file">
              Spotted by the <AgentLink id="sentinel">Sentinel</AgentLink>. Tested by the <AgentLink id="simulator">Simulator</AgentLink> in a Sprite{map.changes.length > 1 && `, with ${allOf(map.changes).toLowerCase()} changes at once`}.
            </p>
          </Summary>
        {item ? (
          <Details
            ref={notes}
            map={map}
            item={item}
            onSelect={onSelect}
            failedTests={map.failedTests}
            before={<button type="button" className="to-change" onClick={() => setChosen(undefined)}>← All changes</button>}
            note={
              <p className={`note ${marks.get(item.id) ?? ""}`}>
                {impact && REASONS[impact.reason](change.field)}
                {!impact && (item.id === change.changedId || item.name === change.operation) &&
                  `${item.kind === "endpoint" ? "In this endpoint's response, " : ""}${change.title}.`}
                {!impact && item.id !== change.changedId && item.name !== change.operation &&
                  "Fireplace does not expect this change to affect it."}
              </p>
            }
          />
        ) : (
          <Changes
            ref={notes}
            map={map}
            selected={change}
            onChange={(index) => { setNumber(index); showSummary(); }}
            onSelect={onSelect}
          />
        )}
        </div>
      </div>
    </div>
  );
}

type ChangesProps = {
  ref: Ref<HTMLElement>;
  map: RepositoryMap;
  selected: Change;
  onChange: (index: number) => void;
  onSelect: (id: string) => void;
};

/** Every API change in the run. The selected one is open. */
function Changes({ ref, map, selected, onChange, onSelect }: ChangesProps) {
  return (
    <section ref={ref} className="details" aria-label="API changes">
      <h2>{map.changes.length === 1 ? "The API change" : `${allOf(map.changes)} API changes`}</h2>
      {map.changes.map((change, index) => (
        <div key={change.title} className={change === selected ? "change open" : "change"}>
          <button type="button" className="pick" aria-pressed={change === selected} onClick={() => onChange(index)}>
            {change.title}
            <small>{change.operation}</small>
          </button>
          {change === selected && (
            <>
              <ul className="reasons">
                {change.affected.map((impact) => (
                  <li key={impact.id} className={isCertain(impact) ? "affected" : "maybe"}>
                    <button type="button" onClick={() => onSelect(impact.id)}>
                      {map.items.find((item) => item.id === impact.id)!.name}
                    </button>
                    <small>{REASONS[impact.reason](change.field)}</small>
                  </li>
                ))}
              </ul>
              {change.before && change.after && (
                <details>
                  <summary>Response before and after</summary>
                  <h3>Before</h3>
                  <pre tabIndex={0}><code>{change.before}</code></pre>
                  <h3>After</h3>
                  <pre tabIndex={0}><code>{change.after}</code></pre>
                </details>
              )}
            </>
          )}
        </div>
      ))}
    </section>
  );
}
