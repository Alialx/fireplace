"use client";

import { useRepository } from "@/components/use-repository";
import type { Monitoring } from "@/lib/live";

const WHEN = { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZone: "UTC", timeZoneName: "short" } as const;
const when = (time: string) => new Date(time).toLocaleString("en-GB", WHEN);

const OUTCOMES: Record<string, string> = {
  reported: "Breaking change reported",
  no_impact: "Change found, no code affected",
  no_change: "No breaking change",
  pull_request: "Pull request opened",
  unresolved: "No repair passed",
  queued: "Waiting to be looked at",
  running: "Being looked at now",
  failed: "Stopped by an error",
};

/** What the scheduled worker watches. Shown only when the dashboard is connected to the API. */
export function Watching({ repositories }: { repositories: Monitoring[] }) {
  const name = useRepository();
  const repository = repositories.find((each) => each.name.split("/").at(-1) === name);
  if (!repository?.watching.length) return null;
  return (
    <section className="watching" aria-label="Monitoring">
      <h2>Watched APIs</h2>
      <p>
        Fireplace checks these for changes and {repository.auto_repair ? "repairs what breaks" : "reports what breaks"}.
      </p>
      <ul>
        {repository.watching.map((api) => (
          <li key={api.url}>
            <a href={api.url}>{api.provider}</a>: every {api.every_hours === 1 ? "hour" : `${api.every_hours} hours`},{" "}
            {api.last_checked_at ? `last checked ${when(api.last_checked_at)}` : "not checked yet"}
            {api.failing && <strong> (the last check failed)</strong>}
          </li>
        ))}
      </ul>
      {repository.jobs.length > 0 && (
        <>
          <h3>Latest changes</h3>
          <ul>
            {repository.jobs.map((job) => (
              <li key={job.created_at + job.provider}>
                {job.provider}, {when(job.created_at)}: {OUTCOMES[job.outcome ?? job.status] ?? job.status}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
