import type { Metadata } from "next";
import { Suspense } from "react";
import { ImpactView } from "@/components/impact";
import { PageHeader } from "@/components/page-header";
import { REPOSITORY_MAPS } from "@/lib/recordings";
import "../map.css";

export const metadata: Metadata = { title: "Change Impact – Fireplace" };

export default function ChangeImpact() {
  return (
    <div className="page">
      <PageHeader title="Change Impact" />
      <Suspense>
        <ImpactView maps={REPOSITORY_MAPS.map((repository) => repository.maps[0])} />
      </Suspense>
    </div>
  );
}
