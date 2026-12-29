import type { Metadata } from "next";
import { Suspense } from "react";
import { AgentsView } from "@/components/agents";
import { PageHeader } from "@/components/page-header";
import { REPAIR_RUNS, REPOSITORY_MAPS } from "@/lib/recordings";
import "../map.css";
import "./agents.css";

export const metadata: Metadata = { title: "Meet the Agents – Fireplace" };

export default function Agents() {
  return (
    <div className="page">
      <PageHeader title="Meet the Agents" />
      <Suspense>
        <AgentsView repositories={REPOSITORY_MAPS} runs={REPAIR_RUNS} />
      </Suspense>
    </div>
  );
}
