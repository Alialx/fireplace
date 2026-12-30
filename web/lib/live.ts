import { RECORDED, type Run } from "@/lib/recordings";

/** One repository's part of the API's answer to `/repositories`. */
export type Monitoring = {
  name: string;
  auto_repair: boolean;
  watching: { provider: string; url: string; every_hours: number; last_checked_at: string | null; failing: boolean }[];
  jobs: { provider: string; status: string; outcome: string | null; created_at: string }[];
};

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

/** The newest run of each repository, or the recorded one. */
export function latestRuns(): Promise<Run[]> {
  return Promise.all(RECORDED.map(async ({ run }) => (await read<Run>(`/repositories/${run.repository}/run`)) ?? run));
}

export async function monitoring(): Promise<Monitoring[]> {
  return (await read<Monitoring[]>("/repositories")) ?? [];
}
