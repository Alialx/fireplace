import bookshopApis from "@/data/fireplace-example.apis.json";
import bookshop from "@/data/fireplace-example.json";
import orders from "@/data/orders_consumer.json";

/** A run, as the backend exports it. */
export type Run = typeof bookshop | typeof orders;
type Graph = { nodes: { id: string; kind: string; key: string }[]; edges: Edge[] };

/** A run on a GitHub repository is named OWNER/NAME. The others used a folder of our examples. */
const nameOf = (run: Run) => run.repository.split("/").at(-1)!;
const sourceOf = (run: Run) =>
  run.repository.includes("/")
    ? `https://github.com/${run.repository}`
    : `https://github.com/Alialx/fireplace/tree/main/examples/${run.repository}`;

type Edge = { source: string; target: string; kind: string; line: number | null };

export type Item = {
  id: string;
  kind: "function" | "endpoint" | "field";
  name: string;
  /** 0 is furthest from the API. Endpoints and fields take the last two columns. */
  column: number;
  /** False for a function the map could not connect to the API. */
  linked: boolean;
  file?: string;
  code?: string;
  bySearch?: boolean;
  tests?: string[];
};
export type Impact = {
  id: string;
  /**
   * Reads the changed field, or relies on a function that does. When no code was seen reading the field:
   * calls its endpoint, or relies on a function that does. Or found by search.
   */
  reason: "reads" | "relies" | "calls" | "relies-on-call" | "search";
};
export type Change = {
  title: string;
  operation: string;
  field: string;
  /** The box that changed: the field, or its endpoint when no code on the map reads the field. */
  changedId: string;
  /** The endpoint's response format. */
  before?: string;
  after?: string;
  affected: Impact[];
};
/** How a repository's code uses one API. */
export type RepositoryMap = {
  api: string;
  repository: string;
  recordedAt: string;
  sourceUrl: string;
  items: Item[];
  links: Edge[];
  changes: Change[];
  failedTests: string[];
  totalTests: number;
  /** Functions that are not on this map, because they do not use this API. */
  hidden: number;
};
export type Repository = {
  name: string;
  /** The API that changed in the recorded run comes first. */
  maps: RepositoryMap[];
  /** Functions in the whole repository, how many use any API, and how many of those a test calls directly. */
  functions: number;
  atRisk: number;
  tested: number;
};

const failedTests = (run: Run) => run.simulation.failed_tests.map((test) => test.split(/::| > | › /).pop()!);

/** Steps from each function to one of `ends`, following calls backwards. */
function distances(ends: string[], calls: Edge[]): Map<string, number> {
  const found = new Map(ends.map((id) => [id, 0]));
  const queue = [...ends];
  for (let id = queue.shift(); id !== undefined; id = queue.shift()) {
    for (const call of calls) {
      if (call.target !== id || found.has(call.source)) continue;
      found.set(call.source, found.get(id)! + 1);
      queue.push(call.source);
    }
  }
  return found;
}

type Schema = { type: string; properties?: Record<string, Schema> };

/** A response schema as short, readable lines. */
function format(schema: Schema, indent = ""): string {
  const fields = Object.entries(schema.properties ?? {}).filter(([, value]) => value);
  if (fields.length === 0) return schema.type;
  return `{\n${fields.map(([name, value]) => `${indent}  ${name}: ${format(value, `${indent}  `)}`).join("\n")}\n${indent}}`;
}

function toChanges(run: Run, links: Edge[]): Change[] {
  const contracts: { method: string; pattern: string; old: unknown; new: unknown }[] = run.contract;
  return run.changes.map((change) => {
    const { operation, field } = change;
    const [method, path] = operation.split(" ");
    const contract = contracts.find(
      (each) => each.method === method && new RegExp(`^${each.pattern}`).test(path.replaceAll(/\{[^}]+\}/g, "1")),
    );
    const fieldId = `field:${operation}#${field}`;
    const readers = new Set(links.filter((link) => link.kind === "depends_on" && link.target === fieldId).map((link) => link.source));
    const types = change.description.match(/`type` changed from `(\w+)` to `(\w+)`/);
    const title = types
      ? `${field} changed from ${types[1]} to ${types[2]}`
      : change.rule.endsWith("property-removed") ? `${field} was removed` : change.description;
    const affected = change.affected.map((each): Impact => {
      const id = `function:${each.function}`;
      if (readers.size > 0) return { id, reason: readers.has(id) ? "reads" : "relies" };
      const calls = links.some((link) => link.source === id && link.target === `endpoint:${operation}`);
      return { id, reason: calls ? "calls" : "relies-on-call" };
    });
    const known = new Set(affected.map((each) => each.id));
    const searched = (run.found_by_search as string[]).map((key): Impact => ({ id: `function:${key}`, reason: "search" }));
    return {
      title,
      operation,
      field,
      changedId: readers.size > 0 ? fieldId : `endpoint:${operation}`,
      before: contract && format(contract.old as Schema),
      after: contract && format(contract.new as Schema),
      affected: [...affected, ...searched.filter((each) => !known.has(each.id))],
    };
  });
}

function toMap(run: Run, api = "", graph: Graph = run.graph, changed = true, onlyLinked = false): RepositoryMap {
  const edges = graph.edges;
  const sources: Record<string, string> = run.sources;
  const bySearch: string[] = changed ? run.found_by_search : [];
  const inTests = new Set(edges.filter((edge) => edge.source.startsWith("module:tests/")).map((edge) => edge.target));
  const nodes = graph.nodes.filter(
    (node) => ["function", "endpoint", "field"].includes(node.kind) && !inTests.has(node.id),
  );
  const ids = new Set(nodes.map((node) => node.id));
  const links = edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target));

  const ends = nodes.filter((node) => node.kind !== "function").map((node) => node.id);
  const toApi = distances(ends, links.filter((link) => link.kind !== "contains"));
  const calls = links.filter((link) => !toApi.has(link.source));
  const others = nodes.map((node) => node.id).filter((id) => !toApi.has(id));
  const toLast = distances(others.filter((id) => !calls.some((call) => call.source === id)), calls);
  const depth = (id: string) => toApi.get(id) ?? (toLast.get(id) ?? 0) + 1;
  const deepest = Math.max(1, ...nodes.map((node) => depth(node.id)));

  const all = nodes.map((node): Item => {
    if (node.kind === "endpoint") return { id: node.id, kind: "endpoint", name: node.key, column: deepest, linked: true };
    if (node.kind === "field") {
      return { id: node.id, kind: "field", name: node.key.split("#")[1], column: deepest + 1, linked: true };
    }
    const [file, name] = node.key.split("::");
    return {
      id: node.id,
      kind: "function",
      name,
      column: deepest - depth(node.id),
      linked: toApi.has(node.id),
      file,
      code: sources[node.key],
      bySearch: bySearch.includes(node.key),
      tests: edges
        .filter((edge) => edge.kind === "validates" && edge.target === node.id)
        .map((edge) => edge.source.split("::")[1]),
    };
  });
  const items = onlyLinked ? all.filter((item) => item.linked || item.bySearch) : all;
  const shown = new Set(items.map((item) => item.id));
  const visible = links.filter((link) => shown.has(link.source) && shown.has(link.target));
  return {
    api,
    repository: nameOf(run),
    recordedAt: run.recorded_at,
    sourceUrl: sourceOf(run),
    items,
    links: visible,
    changes: changed ? toChanges(run, visible) : [],
    failedTests: changed ? failedTests(run) : [],
    totalTests: run.graph.nodes.filter((node) => node.kind === "test").length,
    hidden: all.length - items.length,
  };
}

function toRepository(run: Run, apis?: Record<string, Graph & { title: string }>): Repository {
  const maps = apis
    ? Object.entries(apis).map(([name, graph]) => toMap(run, graph.title, graph, name === run.provider, true))
    : [toMap(run)];
  const users = new Map(
    maps.flatMap((map) => map.items).filter((item) => item.kind === "function" && (item.linked || item.bySearch)).map((item) => [item.id, item]),
  );
  return {
    name: nameOf(run),
    maps,
    functions: maps[0].items.filter((item) => item.kind === "function").length + maps[0].hidden,
    atRisk: users.size,
    tested: [...users.values()].filter((item) => item.tests?.length).length,
  };
}

export type DiffLine = { kind: "added" | "removed" | "same" | "gap"; number?: number; text: string };
export type DiffFile = { path: string; isNew: boolean; lines: DiffLine[] };
export type Repair = {
  strategy: string;
  explanation: string;
  /** Why it was chosen, not chosen or rejected. */
  verdict: string;
  /** The verdict on the chosen repair in a few words. */
  reason: string;
  status: "chosen" | "passed" | "rejected";
  checks: { name: string; passed: boolean }[];
  problems: string[];
  lesson?: string;
  files: DiffFile[];
  added: number;
  removed: number;
};
export type RepairRun = {
  repository: string;
  recordedAt: string;
  sourceUrl: string;
  repairs: Repair[];
  failedTests: string[];
  /** How many earlier repairs were found in memory. */
  /** How long the whole run took. */
  seconds: number;
  /** The Claude model, such as Haiku. */
  model: string;
  lessons: number;
  /** Missing for a practice run on a folder, which can't open one. */
  pullRequest?: string;
};

function parsePatch(patch: string): DiffFile[] {
  return patch.split(/^diff --git /m).slice(1).map((part) => {
    const [head, ...hunks] = part.split(/^(?=@@ )/m);
    const lines: DiffLine[] = [];
    for (const hunk of hunks) {
      const [title, ...body] = hunk.replace(/\n+$/, "").split("\n");
      let [before, after] = title.match(/-(\d+)(?:,\d+)? \+(\d+)/)!.slice(1).map(Number);
      if (lines.length > 0) lines.push({ kind: "gap", text: "" });
      for (const line of body) {
        const text = line.slice(1);
        if (line.startsWith("+")) lines.push({ kind: "added", number: after++, text });
        else if (line.startsWith("-")) lines.push({ kind: "removed", number: before++, text });
        else if (!line.startsWith("\\")) { lines.push({ kind: "same", number: after++, text }); before++; }
      }
    }
    return { path: head.match(/ b\/(.+)/)![1], isNew: head.includes("new file mode"), lines };
  });
}

function toRepairs(run: Run): RepairRun {
  const chosen = run.repairs.find((repair) => repair.selected);
  const repairs = run.repairs.map((repair): Repair => {
    // The same rule as the backend: works with the old format first, then the smallest code change.
    let verdict = "It did not pass every check, so Fireplace rejected it.";
    if (repair.selected) {
      verdict = `It passed every check${repair.works_with_old_format ? ", still works with the old API format" : ""}`;
      verdict += run.repairs.length > 1 ? " and needed the smallest code change." : ".";
    } else if (repair.passed) {
      verdict = chosen?.works_with_old_format && !repair.works_with_old_format
        ? "It passed every check, but it does not work with the old API format."
        : "It passed every check too, but it needed a bigger code change.";
    }
    const files = parsePatch(repair.patch);
    const count = (kind: string) => files.flatMap((file) => file.lines).filter((line) => line.kind === kind).length;
    const lesson = repair.builds_on_lesson ? run.lessons[repair.builds_on_lesson - 1] : undefined;
    return {
      strategy: repair.strategy,
      explanation: repair.explanation,
      verdict,
      reason: [repair.works_with_old_format && "works with both API formats", run.repairs.length > 1 && "smallest code change"]
        .filter(Boolean).join(", ") || "passed every check",
      status: repair.selected ? "chosen" : repair.passed ? "passed" : "rejected",
      checks: [
        ...repair.checks.map(({ name, passed }) => ({ name, passed })),
        // Without other checks it was rejected before any test ran.
        ...(repair.checks.length > 0 ? [{ name: "Still works with the old API format", passed: repair.works_with_old_format }] : []),
      ],
      problems: repair.problems,
      lesson: lesson?.replace(/^.*?Strategy: /s, ""),
      files,
      added: count("added"),
      removed: count("removed"),
    };
  });
  return {
    repository: nameOf(run),
    recordedAt: run.recorded_at,
    sourceUrl: sourceOf(run),
    seconds: run.seconds,
    model: run.model.split("-")[1].replace(/^./, (letter) => letter.toUpperCase()), // claude-haiku-5-5
    repairs,
    failedTests: failedTests(run),
    lessons: run.lessons.length,
    pullRequest: ("pull_request" in run && run.pull_request) || undefined,
  };
}

export const recordedRun: Run = bookshop;

/** The maps to show. `run` is the newest run of the bookshop. Its other APIs keep their recorded maps. */
export function repositoryMaps(run: Run): Repository[] {
  const recorded: Record<string, Graph & { title: string }> = bookshopApis;
  const title = recorded[run.provider]?.title ?? run.provider;
  const changed = run === recordedRun ? recorded[run.provider] : { title, ...run.graph };
  // The API that changed comes first.
  return [toRepository(run, { [run.provider]: changed, ...others(recorded, run.provider) }), toRepository(orders)];
}

const others = <T,>(all: Record<string, T>, name: string) =>
  Object.fromEntries(Object.entries(all).filter(([each]) => each !== name));

export const repairRuns = (run: Run): RepairRun[] => [toRepairs(run), toRepairs(orders)];
