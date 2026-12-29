"use client";

import { useSearchParams } from "next/navigation";
import { REPOSITORIES } from "@/components/choices";

/** The repository chosen on the home page, or the first one. */
export function useRepository(): string {
  const name = useSearchParams().get("repo");
  return name && REPOSITORIES.includes(name) ? name : REPOSITORIES[0];
}
