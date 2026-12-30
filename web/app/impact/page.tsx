import type { Metadata } from "next";
import { Suspense } from "react";
import { ImpactView } from "@/components/impact";
import { PageHeader } from "@/components/page-header";
import { latestRun } from "@/lib/live";
import { repositoryMaps } from "@/lib/recordings";
import "../map.css";

export const metadata: Metadata = { title: "Change Impact – Fireplace" };

/** How often, in seconds, the page may read the API again. */
export const revalidate = 60;

export default async function ChangeImpact() {
  const run = await latestRun();
  return (
    <div className="page">
      <PageHeader title="Change Impact" />
      <Suspense>
        <ImpactView maps={repositoryMaps(run).map((repository) => repository.maps[0])} />
      </Suspense>
    </div>
  );
}
