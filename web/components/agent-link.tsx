import Link from "next/link";
import type { ReactNode } from "react";
import { useRepository } from "@/components/use-repository";

export type AgentId = "orchestrator" | "cartographer" | "sentinel" | "researcher" | "simulator" | "repair" | "verifier";

/** The name of an agent, linked to what it does. */
export function AgentLink({ id, children }: { id: AgentId; children: ReactNode }) {
  return <Link href={`/agents?repo=${useRepository()}&agent=${id}`}>{children}</Link>;
}
