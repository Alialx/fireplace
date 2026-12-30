"use client";

import { useSearchParams } from "next/navigation";
import { REPOSITORIES } from "@/components/choices";

/** The repository chosen on the home page, or the first one. */
export function useRepository(): string {
  const name = useSearchParams().get("repo");
  return REPOSITORIES.find((each) => each.name === name)?.name ?? REPOSITORIES[0].name;
}
