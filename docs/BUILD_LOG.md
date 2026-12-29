# Build log

What was built, in order, and why. The [project brief](PROJECT_BRIEF.md) describes the intended architecture. This log records what exists and where it differs.

## 1. Skeleton

- Set up a uv workspace with two Python packages: `backend/` (API and Orchestrator) and `agent/` (specialist roles and shared contracts).
- Added a Next.js dashboard in `web/` with empty views, and an example API and consumer in `examples/`.
- Wrote the database schema. Graph edges are closed instead of deleted, so history is kept.
- Enforced one rule twice, in the `Verdict` contract and in a database constraint: a repair that failed verification can't be selected.
- Chose the MIT licence.

## 2. Dashboard on Fly.io

- Added a Dockerfile and `fly.toml` in `web/`. One small Machine sleeps when idle.
- Only the dashboard is deployed. It has no login, so it must not show real data yet.

## 3. Service connections

- **Models:** added the Claude API as the default provider. OpenRouter had settings and a key check, which were removed in section 11.
- **PostgreSQL:** `fireplace.setup` applies migrations once each, under a lock. Row-level security is on, because hosts such as Supabase can expose tables through a web API.
- **Pinecone:** one index searches the same text by keyword (BM25) and by meaning, merged in a single request.
- **Sprites:** called the HTTP API directly, because the official Python client can't fork a Sprite. The network allowlist is set before a Sprite first starts.
- **GitHub:** the App signs in with its private key and gets a one-hour token limited to one repository. The client has no merge function.
- `fireplace.check` tests every connection without printing secrets.

## 4. Detection

- **Cartographer** parses Python with Tree-sitter and links functions to endpoints and response fields. URLs it can't resolve are reported, not guessed.
- **Sentinel** compares specifications with `oasdiff`. External references are turned off, so a specification can't make it read other files or hosts.
- **Impact tracing** walks from the changed field to its readers and their callers. A path is as certain as its weakest link.
- **Simulator** runs the repository's own tests with API responses converted to the new format, through a small pytest plugin. Tests that passed before and fail now confirm the break.
- `fireplace.detect` runs all of this and saves the result. Repeating it adds no duplicates.
- Added a PostgreSQL job queue with leases and retries.

## 5. Repair and pull requests

- **Researcher** asks the model for up to three strategies, given the change, the affected code and similar past repairs from Pinecone.
- **Repair agents** each work in a separate copy of the repository, with four tools: read, write, replace text and run tests. The model is called from the Orchestrator, so its key never enters a workspace.
- **Verifier** applies each patch to another clean copy. It rejects patches that delete, skip or weaken tests, or that touch unrelated files. It then runs the tests three ways: as patched, against the new API format, and with the original tests against the new format.
- Among the passing patches, one that also works with the old API format is preferred, because it can be merged before the provider switches. After that, the smallest wins. Pass or fail never depends on a model.
- `fireplace.repair` opens one pull request, or none if nothing passes. It stops if the main branch moved during the repair.
- Each request's cost is estimated and saved. A request is not sent if it could exceed the limit for the run or in total.
- Each attempt is saved as a lesson without code or the repository's name.

## 6. Making the agent and its memory stronger

- **Code search in Pinecone:** each repository's functions are indexed in their own namespace. When the static map can't place a request, because its URL is built at run time, search decides whether that function is related to the change.
- **Better lessons:** a lesson now records which check failed and whether the repair works with the old format. The same lesson is stored once. The Researcher states which lesson a strategy builds on.
- **Merge safety:** the pull request says whether it can be merged now or only after the provider has switched. The first version always chose the smallest patch, which would have failed if merged early.
- **More kinds of change:** the simulation now also covers type changes and a field moved into a nested object.
- **Failure handling:** one failed attempt no longer ends the run, and reaching the spending limit stops it cleanly.
- **`--local` and `--dry-run`** print the patch and open nothing.
- **Agent image:** `deploy/agent.Dockerfile` packages the agent for a Fly.io Machine.

## 7. Running on Fly.io

- **Private app:** the agent runs on a temporary Machine with no public address, which is removed when it finishes. Its keys are Fly secrets, and the GitHub key is written to a file when the Machine starts. The README has the steps.
- **Same change, same investigation:** a specification was identified by its full path, so a run on another computer would have opened a second pull request. It is now identified by provider and file name.
- **Linters:** the Verifier also runs Ruff and mypy, if the repository has them and passed them before the patch. The Repair agent sees the same results.

## 8. Worker and scheduled monitoring

- **Monitor:** `fireplace.monitor` registers a specification's address. A check downloads it, compares it with the last version, and queues a job if there is a breaking change. The new version and the job are saved together, so a crash can't lose a change.
- **Safe downloads:** only `https` addresses on the public internet are allowed. The checked address is the one connected to, redirects are checked again, and size and time are limited.
- **Worker:** runs one job at a time. It renews the job's lease from a separate thread, retries failures up to three times, and returns the job to the queue if it is stopped.
- **Permission first:** a change is only reported until someone approves it with `monitor repair`, or turns on `auto-repair` for the repository.
- **One pull request for each change:** before a repair, the worker looks for a pull request already opened for the same two versions, even if the branch has moved since.
- **Fixes on the way:** a specification that mixed `200` and `default` as keys could not be saved. Mapping one API closed the graph edges of the repository's other APIs. A repair that stopped because the branch moved is now an error, so it is retried.

### How the queue works

From a specification to a result:

```mermaid
flowchart TB
    Spec[Watched specification] --> Check{Breaking change?}
    Check -- no --> Wait[Wait for the next check]
    Check -- yes --> Queue[(Job queue in PostgreSQL)]
    Queue --> Worker[Worker claims one job]
    Worker --> Opened{Pull request already opened?}
    Opened -- yes --> Done[Return that pull request]
    Opened -- no --> Impact{Affected code found?}
    Impact -- no --> None[No impact]
    Impact -- yes --> Allowed{Repairs allowed?}
    Allowed -- no --> Report[Report only]
    Allowed -- yes --> Repair[Repair and verify in Sprites]
    Repair -- a repair passed --> PR[Open a pull request]
    Repair -- none passed --> Unresolved[Unresolved]
    Report -- monitor repair --> Queue
    Unresolved -- monitor repair --> Queue
```

The states of one job:

```mermaid
stateDiagram-v2
    [*] --> queued: breaking change found
    queued --> running: claimed, with a 15 minute lease
    running --> running: lease renewed every 5 minutes
    running --> succeeded: result saved
    running --> queued: error, attempts left
    running --> failed: error on attempt 3
    succeeded --> queued: monitor repair, if only reported or unresolved
    failed --> queued: monitor repair
    succeeded --> [*]
```

- After an error, the job waits 30 seconds before attempt 2 and 2 minutes before attempt 3. With an hourly Machine, it waits for the next run.
- If a worker dies, its lease runs out and another worker can claim the job. That counts as an attempt.
- Each change has one key, so the same change is never queued as a second job.

## 9. Recorded runs for the public demo

- **Export:** `fireplace.repair --export FILE` saves a whole run as JSON: the graph, the changes, the affected code, the lessons used, and every repair with its patch and checks. It includes source code, so only exports of public code may be published.
- **Two recordings** are in `web/data/`, one for each example. They were made from a clean Git copy, because Windows line endings made the patches show whole files as changed.
- **Fix on the way:** if a service stopped every attempt, the run was saved as "no repair passed" and never tried again. It is now an error, so the worker retries it.

## 10. Connectors for Claude, Pinecone and GitHub

- **Gateway Sprite:** connectors only answer requests from inside a Sprite, so one permanent Sprite passes requests on to them. It never runs repository code, and all its other traffic is blocked at the start of each run.
- **No keys needed:** Claude and Pinecone are called through the connectors when `FIREPLACE_GATEWAY_SPRITE` is set. Keys still work without it.
- **Workspaces are refused:** the connectors only accept Sprites whose name starts with `fireplace-gateway-`. Fireplace's own token can't create a Sprite with such a name.
- **GitHub by choice:** the GitHub App stays the default, because it only reaches the repositories it is installed on. `FIREPLACE_GITHUB=connector` uses the connector, which can reach everything its account can. Fireplace then limits itself to listed repositories, to branches that start with `fireplace/`, and to the requests a pull request takes. It can't merge.
- **Fixes on the way:** a deleted Sprite counts toward the plan's limit for about 1.5 seconds longer, which could stop the next step of a repair. Fireplace now waits for its place. Brief failures of the Pinecone connector are retried, and the log names the service and status of a failed request.

## 11. Cleanup

Removed code and settings that nothing used:

- **Agent runner:** an early design ran each role as a separate program in a Sprite. The Orchestrator calls the roles directly, so the runner and its `JobRequest` and `JobResult` messages are gone.
- **Ranking merge:** Pinecone already merges the keyword and meaning rankings.
- **Settings without a feature:** OpenRouter, the Docker runtime, pgvector, GitHub webhooks and Sentry. All but Sentry stay in the brief as planned.
- **Packages:** the TypeScript grammar, the PostgreSQL connection pool and the Sentry client.

## Differences from the brief

- Repair agents run one after another, not in parallel, to fit small Sprites plans.
- The Orchestrator reads and compares code itself. Repository code only runs in Sprites.
- Of the linters and type checkers, the Verifier only runs Ruff and mypy.

## Checked against real services

- A removed response field was traced to the function that reads it and to that function's caller. Two unaffected functions were left out.
- Deliberately bad repairs, including one that deleted the failing test, were all rejected and no pull request was opened.
- All three generated strategies passed verification, and one pull request was opened.
- Running the repair again returned the same pull request.
- Three breaking changes in one API version were repaired in one patch. It covered a function that only the code search found.
- In three trials each, a lesson that one approach had failed and another had passed changed the plan every time: the Researcher dropped the first and led with the second. Without lessons it did neither.
- A crashed attempt did not stop the next one, and a spending limit of zero ended the run without a pull request.
- A dry run on Fly.io traced the change, verified two strategies, printed a patch that works with both API formats, and shut down after about a minute. It cost about $0.003.
- In a Sprite, a patch that added an unused import passed the tests and was rejected by Ruff. The same repository with a clean patch passed.
- On Fly.io, the worker found a change in a specification published on GitHub, traced it to both affected functions and reported it. A second run found nothing to do.
- With both keys removed, a full repair of the orders example found the affected code, verified two strategies and saved its lessons through the connectors. A workspace Sprite was refused by both.
- On Fly.io, the worker repaired the demo repository after approval and opened a pull request, with Claude, Pinecone and GitHub all reached through connectors. It took about a minute and cost about $0.002.

## Known limits

- Detection reads Python only. Simulation needs `uv`, `pytest`, and `httpx` or `requests`.
- Only changes to JSON response bodies are simulated.
- When one field is removed and another of the same type is added, the simulation assumes a rename and carries the value over. Reviewers should confirm that this is true.
- The dashboard is not connected to the data, and the monitor has no page there.
- Two specifications with the same provider and file name in one repository are treated as one API.
- If an API changes twice before the first repair is merged, each change gets its own pull request.
- Two APIs with the same path in one repository share a graph node.
- A repair needs two Sprites at a time, and the gateway Sprite takes a third. The Fly.io trial allows three, so nothing else fits beside one repair.
- With the GitHub connector, the limit to listed repositories is Fireplace's own check, not GitHub's.
- The Pinecone connector can't create an index or delete a namespace.
- The Docker runtime, pgvector memory, OpenRouter and GitHub webhooks are planned but not built.

## To do

### Credentials

- [ ] Replace the Sprites token before 27 January 2027, when it expires. Keep it limited to names that start with `fireplace-`, and update `.env` and the Fly secret.
- [x] Remove the Claude and Pinecone keys from the Fly secrets. The worker uses the connectors there.

### Worker and scheduled monitoring

- [ ] Start the hourly Machine on Fly.io. The worker has run there with `--once`, but nothing is scheduled yet.
- [x] Let the worker open one real pull request.
- [ ] Delete workspaces left behind by a worker that was killed.

### Dashboard UI

The public site is a read-only demo without sign-in. A visitor picks a ready-made repository and explores a recorded run. The site has no keys and no connection to the database, so it can't spend money or show private data.

- [x] Export a real run of each example to `web/data/`.
- [ ] Decide whether to show a rejected repair. Every repair in the two recordings passed, so the demo can't show the Verifier refusing one yet.
- [ ] Repository picker, with a "Recorded from a real run" label and a link to the source.
- [ ] Dependency Explorer: the integration graph, with the code behind each function.
- [ ] Change Impact: pick an API change and see the affected code light up.
- [ ] Repair History: compare the repairs that were tried, with their patches and checks.
- [x] Copy `public/` in `web/Dockerfile`.
- [x] Home page with links to the three views.
- [ ] Check Fly.io's rules for showing its mascot, which is redrawn on the home page.
- [ ] Deploy to Fly.io and check the page on a phone.

Later, only if people use Fireplace with their own repositories through the site:

- [ ] Add read endpoints to the API, which only has `/health`, and load only the part of a graph being viewed.
- [ ] Sign in with GitHub, directly or through WorkOS. The same GitHub App can sign users in and be installed on their repositories, but those are two steps.
- [ ] Check that an installation belongs to the signed-in user, because its ID can be faked. Record who may see which repository.
- [ ] Decide who pays for repairs. Until then, allow only chosen accounts.
