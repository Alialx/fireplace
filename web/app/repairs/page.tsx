import type { Metadata } from "next";
import { Suspense } from "react";
import { PageHeader } from "@/components/page-header";
import { RepairsView } from "@/components/repairs";
import { REPAIR_RUNS } from "@/lib/recordings";
import "../map.css";

export const metadata: Metadata = { title: "Repair History – Fireplace" };

export default function RepairHistory() {
  return (
    <div className="page">
      <PageHeader title="Repair History" />
      <Suspense>
        <RepairsView runs={REPAIR_RUNS} />
      </Suspense>
    </div>
  );
}
