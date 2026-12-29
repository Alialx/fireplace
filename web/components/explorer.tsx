"use client";

import { useCallback, useState } from "react";
import { AgentLink } from "@/components/agent-link";
import { Details } from "@/components/details";
import { IntegrationGraph, MoveHint } from "@/components/integration-graph";
import { Summary } from "@/components/summary";
import { Recorded } from "@/components/recorded";
import { useNotes } from "@/components/use-notes";
import { useRepository } from "@/components/use-repository";
import type { Item, Repository, RepositoryMap } from "@/lib/recordings";

const callsApi = (map: RepositoryMap, item: Item) =>
  map.links.some((link) => link.source === item.id && link.target.startsWith("endpoint:"));

export function Explorer({ repositories }: { repositories: Repository[] }) {
  const name = useRepository();
  const repository = repositories.find((each) => each.name === name)!;
  const { maps, functions, atRisk, tested } = repository;
  const [api, setApi] = useState("");
  const map = maps.find((each) => each.api === api) ?? maps[0];
  const [chosen, setChosen] = useState<string>();
  const { notes, show } = useNotes();
  const onSelect = useCallback((id: string) => { setChosen(id); show(); }, [show]);
  const selected =
    map.items.find((item) => item.id === chosen) ?? map.items.find((item) => callsApi(map, item)) ?? map.items[0];

  // At risk: could break when an API changes. High risk: an API with a breaking change that functions rely on.
  const highRisk = maps.flatMap((each) =>
    each.items
      .filter((item) => item.kind === "endpoint" && each.changes.some((change) => change.operation === item.name))
      .map((item) => ({ item, map: each })),
  );

  return (
    <div className="explorer">
      <div className="intro">
        <p>Select different boxes to see their dependencies and code. <MoveHint /></p>
        <Recorded map={map} />
      </div>
      <div className="split">
        <div className="map">
          {maps.length > 1 && (
            <div className="apis" role="group" aria-label="APIs this repository uses">
              {maps.map((each) => (
                <button key={each.api} type="button" aria-pressed={each === map} onClick={() => setApi(each.api)}>
                  {each.api}{each.changes.length > 0 && <span className="tag">changed</span>}
                </button>
              ))}
            </div>
          )}
          <ul className="legend" aria-hidden="true">
            <li>Function</li>
            <li className="endpoint">API endpoint</li>
            <li className="field">Field in the response</li>
            {map.items.some((item) => !item.linked) && <li className="unlinked">{maps.length > 1 ? "Found by search" : "Not linked to an API"}</li>}
          </ul>
          <IntegrationGraph map={map} selected={selected.id} onSelect={onSelect} />
        </div>
        <div className="notes">
          <Summary
            title="Dependency risk"
            stats={[
              { value: `${Math.round((atRisk / functions) * 100)}%`, label: "of functions rely on an API", tone: "risk" },
              { value: `${highRisk.length}`, label: maps.length > 1 ? `of ${maps.length} APIs with breaking changes` : `${highRisk.length === 1 ? "API" : "APIs"} with breaking changes`, tone: highRisk.length ? "risk" : "good" },
              { value: `${tested}/${atRisk}`, label: "API functions have a direct test", tone: tested < atRisk ? "maybe" : "good" },
            ]}
          >
            <p>{atRisk} of {functions} functions rely on {maps.length > 1 ? "an outside API" : "an API"}, so a change to it could break them. Mapped by the <AgentLink id="cartographer">Cartographer</AgentLink>.</p>
            <ul className="risks">
              {highRisk.map(({ item, map: owner }) => {
                const changes = owner.changes.filter((change) => change.operation === item.name).length;
                return (
                  <li key={item.id}>
                    <button type="button" onClick={() => { setApi(owner.api); onSelect(item.id); }}>{item.name}</button>{" "}
                    <strong>{changes} breaking {changes === 1 ? "change" : "changes"}</strong>
                  </li>
                );
              })}
            </ul>
          </Summary>
        <Details
          ref={notes}
          map={map}
          item={selected}
          onSelect={onSelect}
          note={!selected.linked && (
            <p className="note">
              {selected.bySearch
                ? "The map has no link from this function to an API. Fireplace's search still found it when it looked for code that an API change could break."
                : "Fireplace found no link from this function to an API."}
            </p>
          )}
        />
        </div>
      </div>
    </div>
  );
}
