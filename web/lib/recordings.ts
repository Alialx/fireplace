import python from "@/data/fireplace-demo.json";
import typescript from "@/data/fireplace-demo-ts.json";

/** A run, as the backend exports it. */
export type Run = typeof python | typeof typescript;

/** The recorded runs, in the order of the presents, with a readable name for the API that changed. */
export const RECORDED: { run: Run; api: string }[] = [
  { run: python, api: "Customers" },
  { run: typescript, api: "Orders" },
];

const nameOf = (run: Run) => run.repository.split("/").at(-1)!;
const sourceOf = (run: Run) => `https://github.com/${run.repository}`;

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
};
export type Repository = {
  name: string;
  map: RepositoryMap;
  /** Functions in the whole repository, how many use the API, and how many of those a test calls directly. */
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
    // A nested field, such as customer/email, is on the map by its own name.
    const fieldIds = [field, field.split("/").at(-1)].map((name) => `field:${operation}#${name}`);
    const fieldId = fieldIds.find((id) => links.some((link) => link.kind === "depends_on" && link.target === id)) ?? fieldIds[0];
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

/** Inline tests, as in Vitest and Jest, belong to their file and not to a function with a name. */
function testName(id: string): string {
  const [file, name] = id.replace(/^test:/, "").split("::");
  return name === "(top level)" ? file.split("/").at(-1)! : name;
}

function toMap(run: Run, api: string): RepositoryMap {
  const edges: Edge[] = run.graph.edges;
  const sources: Record<string, string> = run.sources;
  const bySearch: string[] = run.found_by_search;
  const inTests = new Set(edges.filter((edge) => edge.source.startsWith("module:tests/")).map((edge) => edge.target));
  const nodes = run.graph.nodes.filter(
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

  const items = nodes.map((node): Item => {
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
        .map((edge) => testName(edge.source)),
    };
  });
  return {
    api,
    repository: nameOf(run),
    recordedAt: run.recorded_at,
    sourceUrl: sourceOf(run),
    items,
    links,
    changes: toChanges(run, links),
    failedTests: failedTests(run),
    totalTests: run.simulation.total_tests,
  };
}

function toRepository(run: Run, api: string): Repository {
  const map = toMap(run, api);
  const functions = map.items.filter((item) => item.kind === "function");
  const users = functions.filter((item) => item.linked || item.bySearch);
  return {
    name: nameOf(run),
    map,
    functions: functions.length,
    atRisk: users.length,
    tested: users.filter((item) => item.tests?.length).length,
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
  // Size only decides between repairs that are equally safe to merge.
  const bySize = run.repairs.some(
    (repair) => repair.passed && !repair.selected && repair.works_with_old_format === chosen?.works_with_old_format,
  );
  const repairs = run.repairs.map((repair): Repair => {
    // The same rule as the backend: works with the old format first, then the smallest code change.
    let verdict = "It did not pass every check, so Fireplace rejected it.";
    if (repair.selected) {
      verdict = `It passed every check${repair.works_with_old_format ? ", still works with the old API format" : ""}`;
      verdict += bySize ? " and needed the smallest code change." : ".";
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
      reason: [repair.works_with_old_format && "works with both API formats", bySize && "smallest code change"]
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

/** The maps to show. `runs` holds the newest run of each repository, in the order of `RECORDED`. */
export const repositoryMaps = (runs: Run[]): Repository[] => runs.map((run, index) => toRepository(run, RECORDED[index].api));

export const repairRuns = (runs: Run[]): RepairRun[] => runs.map(toRepairs);
