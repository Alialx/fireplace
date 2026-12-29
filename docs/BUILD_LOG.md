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

- **Models:** added the Claude API as the default provider. OpenRouter has settings and a key check, but the repair stage doesn't support it yet.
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
- Added a PostgreSQL job queue with leases and retries. Nothing uses it yet.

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
- **Agent image:** `deploy/agent.Dockerfile` packages the agent for a Fly.io Machine. It has not been built or run yet.

### Differences from the brief

- Repair agents run one after another, not in parallel, to fit small Sprites plans.
- The Orchestrator reads and compares code itself. Repository code only runs in Sprites.
- The Verifier runs tests but not linters or type checkers yet.

### Checked against real services

- A removed response field was traced to the function that reads it and to that function's caller. Two unaffected functions were left out.
- Deliberately bad repairs, including one that deleted the failing test, were all rejected and no pull request was opened.
- All three generated strategies passed verification, and one pull request was opened.
- Running the repair again returned the same pull request.
- Three breaking changes in one API version were repaired in one patch. It covered a function that only the code search found.
- In three trials each, a lesson that one approach had failed and another had passed changed the plan every time: the Researcher dropped the first and led with the second. Without lessons it did neither.
- A crashed attempt did not stop the next one, and a spending limit of zero ended the run without a pull request.

## Known limits

- Detection reads Python only. Simulation needs `uv`, `pytest`, and `httpx` or `requests`.
- Only changes to JSON response bodies are simulated.
- When one field is removed and another of the same type is added, the simulation assumes a rename and carries the value over. Reviewers should confirm that this is true.
- The dashboard is not connected to the data, and there is no scheduled monitoring yet.
- The Docker runtime and pgvector memory are designed but not built.

## To do

### Run the agent on Fly.io

- [ ] Build the image from `deploy/agent.Dockerfile`.
- [ ] Create a private Fly app for the agent, with no public address.
- [ ] Store the database, Sprites, Pinecone, Claude and GitHub App keys as Fly secrets.
- [ ] Run one test repair there with `--dry-run`, and confirm that the Machine shuts down afterwards.
- [ ] Add the steps to the README once they work.

### Demo

- [ ] Open a pull request with the current version. The existing example pull request came from the first version, so its repair only works after the provider has switched. Fireplace opens one pull request per API change, so this needs a different change or repository.
- [ ] Record the demo with `examples/orders_consumer`, which shows code search, lessons and several breaking changes in one run.
- [ ] Make the example repository public, so that its pull request can be viewed.
