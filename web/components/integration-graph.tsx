"use client";

import cytoscape, { type ElementDefinition } from "cytoscape";
import { useEffect, useRef } from "react";

export function IntegrationGraph({ elements }: { elements: ElementDefinition[] }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const graph = cytoscape({
      container: container.current,
      elements,
      layout: { name: "breadthfirst", directed: true },
      style: [{ selector: "node", style: { label: "data(label)" } }],
    });
    return () => graph.destroy();
  }, [elements]);

  return <div ref={container} className="graph" role="img" aria-label="Integration graph" />;
}
