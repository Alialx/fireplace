import { recordedRun, type Run } from "@/lib/recordings";

/** One repository's part of the API's answer to `/repositories`. */
export type Monitoring = {
  name: string;
  auto_repair: boolean;
  watching: { provider: string; url: string; every_hours: number; last_checked_at: string | null; failing: boolean }[];
  jobs: { provider: string; status: string; outcome: string | null; created_at: string }[];
};

/** The repositories shown, by their full names. A practice run on a folder is never on the API. */
const LIVE = "Alialx/fireplace-example";

/**
 * Reads from Fireplace's API, or returns undefined when none is set or it has no such page.
 * Any other failure is an error, so Next.js keeps showing the last page that worked.
 */
async function read<T>(path: string): Promise<T | undefined> {
  const api = process.env.FIREPLACE_API_URL;
  if (!api) return undefined;
  const response = await fetch(api.replace(/\/$/, "") + path, { next: { revalidate: 60 }, signal: AbortSignal.timeout(10_000) });
  if (response.status === 404) return undefined;
  if (!response.ok) throw new Error(`Fireplace's API answered ${response.status}`);
  return response.json();
}

/** The newest run of the example repository, or the recorded one. */
export async function latestRun(): Promise<Run> {
  return (await read<Run>(`/repositories/${LIVE}/run`)) ?? recordedRun;
}

export async function monitoring(): Promise<Monitoring[]> {
  return (await read<Monitoring[]>("/repositories")) ?? [];
}
