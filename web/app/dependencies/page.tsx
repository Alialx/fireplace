import type { Metadata } from "next";
import { Suspense } from "react";
import { Explorer } from "@/components/explorer";
import { PageHeader } from "@/components/page-header";
import { REPOSITORY_MAPS } from "@/lib/recordings";
import "../map.css";

export const metadata: Metadata = { title: "Dependency Explorer – Fireplace" };

export default function DependencyExplorer() {
  return (
    <div className="page">
      <PageHeader title="Dependency Explorer" />
      <Suspense>
        <Explorer repositories={REPOSITORY_MAPS} />
      </Suspense>
    </div>
  );
}
