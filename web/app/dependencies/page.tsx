import type { Metadata } from "next";
import { Suspense } from "react";
import { Explorer } from "@/components/explorer";
import { PageHeader } from "@/components/page-header";
import { Watching } from "@/components/watching";
import { latestRun, monitoring } from "@/lib/live";
import { repositoryMaps } from "@/lib/recordings";
import "../map.css";

export const metadata: Metadata = { title: "Dependency Explorer – Fireplace" };

/** How often, in seconds, the page may read the API again. */
export const revalidate = 60;

export default async function DependencyExplorer() {
  const [run, watched] = await Promise.all([latestRun(), monitoring()]);
  return (
    <div className="page">
      <PageHeader title="Dependency Explorer" />
      <Suspense>
        <Explorer repositories={repositoryMaps(run)} />
        <Watching repositories={watched} />
      </Suspense>
    </div>
  );
}
