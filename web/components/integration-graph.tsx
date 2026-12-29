"use client";

import cytoscape, { type Core } from "cytoscape";
import { type KeyboardEvent, useEffect, useRef } from "react";
import type { Item, RepositoryMap } from "@/lib/recordings";

const COLOURS = { function: "#6b4fd8", endpoint: "#d9641c", field: "#17875c" };
const NARROW = 620;
const HEIGHT = 46;
const GAP = 28;
const CHARACTER = 8.5; // width of one in the font of the boxes
const EDGE = 60; // pixels between the edge of the frame and the last box in it
const WIDTHS = { function: 120, endpoint: 150, field: 90 }; // at least

/** Wide enough for the longest name of its kind, so the whole map can be drawn as large as possible. */
function widthOf(items: Item[], kind: Item["kind"]) {
  const longest = Math.max(0, ...items.filter((item) => item.kind === kind).map((item) => Math.max(...item.name.split(" ").map((part) => part.length))));
  return Math.max(WIDTHS[kind], longest * CHARACTER + 14);
}

/** Functions on the left with callers just above what they call, and the API on the right. */
function placeNarrow({ items, links }: RepositoryMap) {
  const rows: Item[] = [];
  const add = (item: Item) => {
    if (rows.includes(item)) return;
    const callers = items.filter((other) => links.some((link) => link.source === other.id && link.target === item.id));
    callers.filter((caller) => caller.column < item.column).forEach(add);
    rows.push(item);
  };
  const functions = items.filter((item) => item.kind === "function").sort((a, b) => b.column - a.column);
  functions.filter((item) => item.linked).forEach(add);
  functions.filter((item) => !item.linked).forEach(add);
  const api = items.filter((item) => item.kind !== "function").sort((a, b) => a.column - b.column);
  const at = new Map(rows.map((item, row) => [item.id, { x: 0, y: row * 84 }]));
  api.forEach((item, row) => at.set(item.id, { x: 186, y: row * 84 }));
  return { height: Math.max(rows.length, api.length) * 84 + 10, at };
}

/** Columns from left to right, ending at the API. */
function placeWide({ items }: RepositoryMap) {
  const order = (item: Item) => (item.linked ? 0 : 100) + item.column;
  const sorted = [...items].sort((a, b) => order(a) - order(b));
  const linked = sorted.filter((item) => item.linked);
  const columns = [...new Set(linked.map((item) => item.column))].map((column) => linked.filter((item) => item.column === column));
  const tallest = Math.max(...columns.map((members) => members.length));
  const at = new Map<string, { x: number; y: number }>();
  const xs: number[] = [];
  const kinds = [...new Set(items.map((item) => item.column))].sort((a, b) => a - b)
    .map((column) => [column, items.find((item) => item.column === column)!.kind] as const);
  let left = 0;
  for (const [column, kind] of kinds) {
    const width = widthOf(items, kind);
    xs[column] = left + width / 2;
    left += width + GAP;
  }
  for (const members of columns) {
    members.forEach((item, row) => at.set(item.id, { x: xs[item.column], y: (row + (tallest - members.length) / 2) * 92 }));
  }
  // Functions without a link to the API go underneath.
  const rows = new Map<number, number>();
  for (const item of sorted.filter((item) => !item.linked)) {
    const row = rows.get(item.column) ?? 0;
    rows.set(item.column, row + 1);
    at.set(item.id, { x: xs[item.column], y: (tallest + 0.25) * 92 + row * 70 });
  }
  return { height: Math.max(...[...at.values()].map(({ y }) => y)) + HEIGHT + 60, at };
}

/** Shows the whole map. */
function fit(cy: Core) {
  cy.fit(undefined, 14);
  if (cy.zoom() > 1.5) { cy.zoom(1.5); cy.center(); }
}

export function MoveHint() {
  return (
    <>
      <span className="with-mouse">Drag the map to move it.</span>
      <span className="with-touch">Use two fingers to move the map.</span>
    </>
  );
}

export type Mark = "changed" | "affected" | "maybe";

type Props = {
  map: RepositoryMap;
  selected?: string;
  /** Lights up these boxes instead of the ones next to the selected box. */
  marks?: Map<string, Mark>;
  onSelect: (id: string) => void;
};

export function IntegrationGraph({ map, selected, marks, onSelect }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const graph = useRef<Core>(null);

  useEffect(() => {
    const box = container.current!;
    const font = getComputedStyle(box).getPropertyValue("--font-code") || "monospace";
    const cy = cytoscape({
      container: box,
      boxSelectionEnabled: false,
      autoungrabify: true,
      minZoom: 0.2,
      maxZoom: 3,
      elements: [
        ...map.items.map((item) => ({
          data: { id: item.id, label: item.name.replace(" ", "\n"), short: item.name.replace(" ", "\n").replaceAll("/{", "\n/{") },
          classes: item.linked ? item.kind : "function unlinked",
        })),
        ...map.links.map((link) => ({ data: { source: link.source, target: link.target }, classes: link.kind })),
      ],
      style: [
        {
          selector: "node",
          style: {
            label: "data(label)", "text-wrap": "wrap", "text-valign": "center", "text-halign": "center",
            "font-family": font, "font-size": 14, color: "#000",
            width: widthOf(map.items, "function"), height: HEIGHT, shape: "round-rectangle",
            "background-color": "#f4f1fe", "border-width": 2, "border-color": COLOURS.function,
          },
        },
        { selector: ".endpoint", style: { width: widthOf(map.items, "endpoint"), shape: "cut-rectangle", "background-color": "#fff3ea", "border-color": COLOURS.endpoint } },
        { selector: ".field", style: { width: widthOf(map.items, "field"), shape: "ellipse", "background-color": "#eaf7f1", "border-color": COLOURS.field } },
        { selector: ".narrow", style: { label: "data(short)", width: 136, "font-size": 12 } },
        { selector: ".field.narrow", style: { width: 110 } },
        { selector: ".unlinked", style: { "background-color": "#fff", "border-color": "#767487", "border-style": "dashed" } },
        {
          selector: "edge",
          style: {
            width: 2, "line-color": "#a9a5bd", "target-arrow-color": "#a9a5bd", "target-arrow-shape": "triangle", "curve-style": "bezier",
          },
        },
        { selector: "edge.contains", style: { "line-style": "dotted", "target-arrow-shape": "none" } },
        // Faded boxes stay solid, so lines behind them do not show through.
        { selector: "node.far", style: { "text-opacity": 0.6, "border-opacity": 0.4 } },
        { selector: "edge.far", style: { opacity: 0.35 } },
        { selector: "edge.near", style: { width: 3, "line-color": "#1d1b3b", "target-arrow-color": "#1d1b3b" } },
        { selector: ".affected", style: { "background-color": "#fde7ea", "border-color": "#c4233b", "border-width": 3, "border-style": "solid" } },
        { selector: ".maybe", style: { "background-color": "#fff5d9", "border-color": "#96650a", "border-width": 3, "border-style": "dashed" } },
        { selector: ".changed", style: { "background-color": "#1d1b3b", "border-color": "#1d1b3b", color: "#fff" } },
        { selector: "node.chosen", style: { "border-width": 5 } },
      ],
    });
    graph.current = cy;
    // A canvas does not redraw by itself when its font arrives.
    document.fonts.load(`14px ${font}`).then(() => { if (!cy.destroyed()) cy.style().update(); });
    cy.on("tap", "node", (event) => onSelect(event.target.id()));
    cy.on("mouseover", "node", () => { box.style.cursor = "pointer"; });
    cy.on("mouseout", "node", () => { box.style.cursor = ""; });

    // Cytoscape takes every swipe and scroll, which would trap the page. One finger or a plain scroll moves
    // the page. Two fingers, or a scroll with Ctrl (also a pinch on a trackpad), move the map. Taps arrive as clicks.
    let twoFingers = false;
    const onTouch = (event: TouchEvent) => {
      if (event.touches.length > 1) twoFingers = true;
      if (!twoFingers) return event.stopPropagation();
      if (event.cancelable) event.preventDefault();
      if (event.touches.length === 0) twoFingers = false;
    };
    const onWheel = (event: WheelEvent) => { if (!event.ctrlKey) event.stopPropagation(); };
    const touches = ["touchstart", "touchmove", "touchend", "touchcancel"] as const;
    for (const name of touches) box.addEventListener(name, onTouch, { capture: true, passive: false });
    const frame = box.parentElement!; // Cytoscape listens on the box itself, and would see the scroll first.
    frame.addEventListener("wheel", onWheel, { capture: true });

    // At least one box always stays in the frame, so the map can't get lost.
    cy.on("viewport", () => {
      const into = (at: number, size: number) => Math.max(0, EDGE - at) + Math.min(0, size - EDGE - at);
      const moves = cy.nodes().map((node) => {
        const { x, y } = node.renderedPosition();
        return { x: into(x, cy.width()), y: into(y, cy.height()) };
      });
      const least = moves.reduce((a, b) => (Math.hypot(b.x, b.y) < Math.hypot(a.x, a.y) ? b : a));
      if (Math.hypot(least.x, least.y) > 1) cy.panBy(least);
    });

    let width = 0;
    let tall = 0;
    const resize = new ResizeObserver(() => {
      if (box.clientWidth === width && box.clientHeight === tall) return;
      width = box.clientWidth;
      tall = box.clientHeight;
      const narrow = width < NARROW;
      const { height, at } = narrow ? placeNarrow(map) : placeWide(map);
      cy.nodes().toggleClass("narrow", narrow);
      box.style.minHeight = `${narrow ? height : Math.min(height, 380)}px`;
      cy.resize();
      cy.nodes().positions((node) => at.get(node.id())!);
      if (!narrow) {
        // Spread the rows out to use the height of the map.
        const drawn = cy.nodes().boundingBox();
        const stretch = Math.min(1.8, Math.max(1, (drawn.w * cy.height()) / cy.width() / drawn.h));
        cy.nodes().positions((node) => ({ x: node.position("x"), y: node.position("y") * stretch }));
      }
      fit(cy);
    });
    resize.observe(box);
    return () => {
      for (const name of touches) box.removeEventListener(name, onTouch, { capture: true });
      frame.removeEventListener("wheel", onWheel, { capture: true });
      resize.disconnect();
      cy.destroy();
    };
  }, [map, onSelect]);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    cy.elements().removeClass("chosen near far changed affected maybe");
    const node = cy.getElementById(selected ?? "");
    let near = node.closedNeighborhood();
    if (marks) {
      const marked = cy.nodes().filter((each) => marks.has(each.id()));
      marked.forEach((each) => { each.addClass(marks.get(each.id())!); });
      near = marked.union(marked.edgesWith(marked));
    }
    node.addClass("chosen").removeClass("far");
    near.edges().addClass("near");
    cy.elements().not(near).addClass("far");
  }, [map, selected, marks]);

  // A box chosen from the notes could be outside the frame.
  useEffect(() => {
    const cy = graph.current;
    const node = cy?.getElementById(selected ?? "");
    if (!cy || !node?.length) return;
    const { x, y } = node.renderedPosition();
    if (x < 0 || y < 0 || x > cy.width() || y > cy.height()) cy.center(node);
  }, [map, selected]);

  function zoom(by: number) {
    const cy = graph.current!;
    cy.zoom({ level: cy.zoom() * by, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  /** The boxes are on a canvas, which has nothing to tab to, so the arrow keys step through them. */
  function step(event: KeyboardEvent) {
    const by = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!by) return;
    event.preventDefault();
    const { items } = map;
    const now = items.findIndex((item) => item.id === selected);
    onSelect(items[now < 0 ? 0 : (now + by + items.length) % items.length].id);
  }

  return (
    <div className="frame">
      <div
        ref={container}
        className="graph"
        role="application"
        tabIndex={0}
        aria-label="Map of functions and APIs. Use the arrow keys to select a box."
        onKeyDown={step}
      />
      <div className="zoom" role="group" aria-label="Map size">
        <button type="button" aria-label="Zoom in" onClick={() => zoom(1.3)}>+</button>
        <button type="button" aria-label="Zoom out" onClick={() => zoom(1 / 1.3)}>−</button>
        <button type="button" onClick={() => fit(graph.current!)}>Reset</button>
      </div>
    </div>
  );
}
