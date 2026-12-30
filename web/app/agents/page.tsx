import type { Metadata } from "next";
import { Suspense } from "react";
import { AgentsView } from "@/components/agents";
import { PageHeader } from "@/components/page-header";
import { latestRun } from "@/lib/live";
import { repairRuns, repositoryMaps } from "@/lib/recordings";
import "../map.css";
import "./agents.css";

export const metadata: Metadata = { title: "Meet the Agents – Fireplace" };

/** How often, in seconds, the page may read the API again. */
export const revalidate = 60;

export default async function Agents() {
  const run = await latestRun();
  return (
    <div className="page">
      <PageHeader title="Meet the Agents" />
      <Suspense>
        <AgentsView repositories={repositoryMaps(run)} runs={repairRuns(run)} />
      </Suspense>
    </div>
  );
}
