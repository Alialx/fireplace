import type { Metadata } from "next";
import { Suspense } from "react";
import { PageHeader } from "@/components/page-header";
import { RepairsView } from "@/components/repairs";
import { latestRun } from "@/lib/live";
import { repairRuns } from "@/lib/recordings";
import "../map.css";

export const metadata: Metadata = { title: "Repair History – Fireplace" };

/** How often, in seconds, the page may read the API again. */
export const revalidate = 60;

export default async function RepairHistory() {
  const run = await latestRun();
  return (
    <div className="page">
      <PageHeader title="Repair History" />
      <Suspense>
        <RepairsView runs={repairRuns(run)} />
      </Suspense>
    </div>
  );
}
