import type { Metadata } from "next";
import { Suspense } from "react";
import { AgentsView } from "@/components/agents";
import { PageHeader } from "@/components/page-header";
import { latestRuns } from "@/lib/live";
import { repairRuns, repositoryMaps } from "@/lib/recordings";
import "../map.css";
import "./agents.css";

export const metadata: Metadata = { title: "Meet the Agents – Fireplace" };

/** How often, in seconds, the page may read the API again. */
export const revalidate = 60;

export default async function Agents() {
  const runs = await latestRuns();
  return (
    <div className="page">
      <PageHeader title="Meet the Agents" />
      <Suspense>
        <AgentsView repositories={repositoryMaps(runs)} runs={repairRuns(runs)} />
      </Suspense>
    </div>
  );
}
