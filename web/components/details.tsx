import type { ReactNode, Ref } from "react";
import type { Item, RepositoryMap } from "@/lib/recordings";

type Props = {
  ref: Ref<HTMLElement>;
  map: RepositoryMap;
  item: Item;
  onSelect: (id: string) => void;
  /** Names of tests that failed against the new API. */
  failedTests?: string[];
  /** Shown above the name. */
  before?: ReactNode;
  /** Shown above the code. */
  note?: ReactNode;
};

/** The notes on one box of the map. */
export function Details({ ref, map, item, onSelect, failedTests = [], before, note }: Props) {
  const find = (id: string) => map.items.find((each) => each.id === id)!;
  const uses = map.links.filter((link) => link.source === item.id && link.kind !== "contains");
  const usedBy = map.links.filter((link) => link.target === item.id && link.kind !== "contains");
  const fields = map.links.filter((link) => link.source === item.id && link.kind === "contains");
  const list = (title: string, links: typeof uses, end: "source" | "target") =>
    links.length > 0 && (
      <>
        <h3>{title}</h3>
        <ul>
          {links.map((link) => (
            <li key={link[end]}>
              <button type="button" onClick={() => onSelect(link[end])}>{find(link[end]).name}</button>
              {link.line !== null && <small> line {link.line}</small>}
            </li>
          ))}
        </ul>
      </>
    );

  return (
    <section ref={ref} className="details" aria-live="polite" aria-label="Notes">
      {before}
      <h2>{item.name}</h2>
      <p className="file">{item.file ?? (item.kind === "endpoint" ? "API endpoint" : "Field in an API response")}</p>
      {note}
      {item.code && <pre tabIndex={0}><code>{item.code}</code></pre>}
      {list("Uses", uses, "target")}
      {list("Fields used in this repository", fields, "target")}
      {list("Used by", usedBy, "source")}
      {item.tests && (
        <>
          <h3>Checked by</h3>
          {item.tests.length > 0 ? (
            <ul>
              {item.tests.map((test) => (
                <li key={test}>
                  <code>{test}</code>
                  {failedTests.includes(test) && <small className="failed"> failed with the new API</small>}
                </li>
              ))}
            </ul>
          ) : (
            <p>No test checks this function directly.</p>
          )}
        </>
      )}
    </section>
  );
}
