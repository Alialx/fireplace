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
- **PostgreSQL:** `fireplace.setup` applies migrations once each, under a lock. Row-level security is on, because some PostgreSQL hosts expose tables through a web API.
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

## 7. Running on Fly.io

- **Private app:** the agent ran on a temporary Machine with no public address. Section 12 replaced this.
- **Same change, same investigation:** a specification was identified by its full path, so a run on another computer would have opened a second pull request. It is now identified by provider and file name.
- **Linters:** the Verifier also runs Ruff and mypy, if the repository has them and passed them before the patch. The Repair agent sees the same results.

## 8. Worker and scheduled monitoring

- **Monitor:** `fireplace.monitor` registers a specification's address. A check downloads it, compares it with the last version, and queues a job if there is a breaking change. The new version and the job are saved together, so a crash can't lose a change.
- **Safe downloads:** only `https` addresses on the public internet are allowed. The checked address is the one connected to, redirects are checked again, and size and time are limited.
- **Worker:** runs one job at a time. It renews the job's lease from a separate thread, retries failures up to three times, and returns the job to the queue if it is stopped.
- **Leftover workspaces:** a killed worker can't delete its Sprites. Each round, the worker first deletes workspaces older than an hour. Names must match exactly, because its token also reaches the gateway Sprite.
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

- After an error, the job waits 30 seconds before attempt 2 and 2 minutes before attempt 3. With an hourly schedule, it waits for the next run.
- If a worker dies, its lease runs out and another worker can claim the job. That counts as an attempt.
- Each change has one key, so the same change is never queued as a second job.

## 9. Recorded runs for the public demo

- **Export:** `fireplace.repair --export FILE` saves a whole run as JSON: the graph, the changes, the affected code, the lessons used, and every repair with its patch and checks. It includes source code, so only exports of public code may be published.
- **Two recordings** are in `web/data/`, one for each example. They were made from a clean Git copy, because Windows line endings made the patches show whole files as changed.
- **Fix on the way:** if a service stopped every attempt, the run was saved as "no repair passed" and never tried again. It is now an error, so the worker retries it.

## 10. Connectors for Claude, Pinecone and GitHub

- **Gateway Sprite:** connectors only answer requests from inside a Sprite, so one permanent Sprite passed requests on to them. In section 12, Fireplace moved into that Sprite.
- **No keys needed:** Claude and Pinecone are called through the connectors. Keys still work without them.
- **Workspaces are refused:** the connectors only accept Sprites whose name starts with `fireplace-gateway-`. Fireplace's own token can't create a Sprite with such a name.
- **GitHub by choice:** the GitHub App stays the default, because it only reaches the repositories it is installed on. Without an App, Fireplace uses the connector, which can reach everything its account can. Fireplace then limits itself to listed repositories, to branches that start with `fireplace/`, and to the requests a pull request takes. It can't merge.
- **Fixes on the way:** a deleted Sprite counts toward the plan's limit for about 1.5 seconds longer, which could stop the next step of a repair. Fireplace now waits for its place. Brief failures of the Pinecone connector are retried, and the log names the service and status of a failed request.

## 11. Cleanup

Removed code and settings that nothing used:

- **Agent runner:** an early design ran each role as a separate program in a Sprite. The Orchestrator calls the roles directly, so the runner and its `JobRequest` and `JobResult` messages are gone.
- **Ranking merge:** Pinecone already merges the keyword and meaning rankings.
- **Settings without a feature:** OpenRouter, the Docker runtime, pgvector, GitHub webhooks and Sentry. OpenRouter and webhooks stay in the brief as planned.
- **Packages:** the TypeScript grammar, the PostgreSQL connection pool and the Sentry client.

## 12. A public example with eight APIs

- **[fireplace-example](https://github.com/Alialx/fireplace-example)** is a made-up bookshop. Its API descriptions are in `examples/bookshop_api/`.
- **Real run from the Sprite:** a payments change was traced to six functions, and a seventh was found by search. Fireplace tried three repairs and rejected one, because it edited a test file. It opened [a pull request](https://github.com/Alialx/fireplace-example/pull/1), and the repository's own tests pass on it. The run took 112 seconds and cost about $0.008.
- **Other APIs are left alone:** calls to a repository's other APIs were reported as "could not resolve" and searched as if they might be affected. Only addresses that are built at run time are now.
- **Recordings** include the link to the pull request, and a pull request lists each function once.

## 13. Dashboard, live data and CI

- **Pages:** the home page is a drawing of a fireplace, where the presents choose a repository and the stockings lead to the pages. Dependency Explorer, Change Impact and Repair History replaced the empty views of section 1, and Meet the Agents shows what each role did in a run.
- **Saved runs:** every repair of a GitHub repository saves its whole run in the database, in the same format as `--export`. Dry runs and folders are not saved.
- **Read API:** `/repositories` lists watched APIs and recent jobs, and `/repositories/OWNER/NAME/run` returns the newest run that tried a repair. There is no login, so only repositories in `FIREPLACE_PUBLIC_REPOSITORIES` are shown, and none are by default. A private repository gets the same answer as an unknown one.
- **Live pages:** with `FIREPLACE_API_URL` set, the dashboard reads the API at most once a minute, and keeps the last page that worked if the API is down. Without it, or before the first saved run, it shows the recordings. Only the API that changed is live: the bookshop's other maps stay recorded.
- **CI:** GitHub Actions checks every pull request with Ruff, mypy, all tests that need no paid service, including the database ones, and a build of the dashboard.

## 14. Detection in eight languages

Several ways to find the affected functions were compared on small projects in Python, TypeScript, JavaScript, Go, Java, C#, Ruby and PHP. Sets A and B were written separately, by a Claude agent that did not see the detectors. A case is right when exactly the expected functions are found.

| Approach | Set A, 40 cases | Set B, 32 cases |
| --- | --- | --- |
| Python-only parser, as before | 0 | 0 |
| Text search | 14 | 5 |
| Rules for all languages | 20 | 11 |
| Model alone | 32 | not run |
| **Parser for structure, model for meaning** | **37** | **24** |

- **These are first scores.** Later fixes, made after seeing the mistakes, bring the chosen approach to 39 of 40 and 29 of 32. Expect new code to be closer to the first scores.
- **One set of rules:** the parsers name the same things alike, so a new language needs its file endings, its parser and a test project.
- **The model** is Claude Haiku 5.5. It cost about $0.001 to $0.002 for each of these projects.
- **JavaScript was considered** and not needed. The same parsers gave the same result from Node.js in 71 of 72 files, and the last one differed by parser version. The TypeScript compiler found the same calls as matching by name.
- **Only Python was repaired** at this point. Section 16 adds TypeScript and JavaScript.

## 15. Repairs in TypeScript and JavaScript

- **One repair process:** what differs between languages is in `orchestrator/toolchains.py`: how to install and test, which files a repair may change, and what counts as a deleted, skipped or weakened test. Everything else is shared.
- **Simulation:** tests fake responses in many ways, such as a stubbed `fetch`, a mocked axios or a client passed in. Instead of replacing each, Fireplace copies the code and wraps the requests it makes, so the response arrives in the new format whichever way it was faked. Line numbers stay the same and the repository itself is not changed.
- **Checked against** `fetch`, axios, ky and an own client class, faked with Vitest, Jest, MSW and axios-mock-adapter, in 33 tests. A test also checks that this simulator and the Python one change data alike.
- **Installing** never runs the packages' install scripts, and a workspace can only reach the npm registry.
- **Shared clients:** the first real repair failed, because every fix changed the file that makes the request, and only files that read a changed field were allowed. A repair may now also change the files that make the changed request, and files with only types that the affected code imports. This applies to Python too.
- **Fairer lessons:** a patch rejected by a review rule is no longer saved as a failed strategy, because the rule says nothing about the strategy.
- **Dashboard:** it now shows a Python and a TypeScript repository, `fireplace-demo` and `fireplace-demo-ts`, each with its language, in place of the bookshop and the local orders example. Runs now also record how many tests a repository has, because inline tests, as in Vitest and Jest, are not separate functions on the map.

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
- A repair started by a Fly.io automation ran for 81 seconds with nobody connected. The Sprite stayed awake until it finished.
- A repair was killed while it worked and left two Sprites behind. The cleanup kept them while they were new, deleted both when told two hours had passed, and left the gateway Sprite alone.
- With the new detection, a full local repair of the orders example linked all four affected functions directly, including the one whose URL is built at run time, which used to need the code search. Both strategies passed every check and also work with the old API. It took 131 seconds and cost $0.0067, of which detection was $0.0005. No Sprite was left behind.
- That run used a folder checked out on Windows, and its patch showed every line as changed, because the agent replaced CRLF with LF. Files now keep their own line endings. In a second run, the selected patch added 25 lines and removed 3, and both strategies passed again.
- With the new detection, a repair of the demo repository opened a pull request and saved its run in the database. Both strategies passed, and it took 95 seconds and cost $0.003. It was started from a computer, with the GitHub App.
- TypeScript and Go were checked with the real specification comparison and model, but without the database.
- The TypeScript orders example was repaired: both strategies passed the tests, the new API format and the type checker, for $0.0052. A JavaScript project with axios, Jest and pnpm was too, for $0.0047. The Python example still passed afterwards. None of these runs opened a pull request.
- A repair of a TypeScript repository on GitHub opened a pull request that changes one file and works with both API versions. Its 5 tests and the type checker also passed in a separate copy of the branch. It cost $0.0039. The gateway Sprite repaired the same project too, without opening a pull request.

## Known limits

- Only Python, TypeScript and JavaScript can be repaired. Python needs `uv`, `pytest`, and `httpx` or `requests`. The others need a lock file of `npm` or `pnpm`, Vitest or Jest, and a single package. Yarn, Bun and workspaces are only reported.
- Packages that need an install script, or a download from somewhere other than the npm registry, may not work in a workspace.
- In TypeScript and JavaScript, a request is recognised by the name of the call, such as `fetch` or `get`. A client with other names, such as one generated from the specification, is not simulated unless its own code in the repository makes the request.
- Detection can miss code or report too much. A known miss is a required field of a typed model: when it goes, loading the model fails, even for callers that never read the field.
- Calls are matched by name, helped by declared types. Two methods with the same name can be confused.
- The model reads up to three batches of 60,000 characters. In a larger repository, Fireplace says how many files were left out.
- Only changes to JSON response bodies are simulated.
- When one field is removed and another of the same type is added, the simulation assumes a rename and carries the value over. Reviewers should confirm that this is true.
- The public dashboard is a demo that shows only the recordings. It has no sign-in and is not connected to the API. To use Fireplace on their own code, people set it up in their own Fly.io account.
- The dashboard has two fixed repositories, `fireplace-demo` and `fireplace-demo-ts`, and shows one API for each.
- Two specifications with the same provider and file name in one repository are treated as one API.
- If an API changes twice before the first repair is merged, each change gets its own pull request.
- Two APIs with the same path in one repository share a graph node.
- A repair needs two Sprites at a time, and the gateway Sprite takes a third. The Fly.io trial allows three, so nothing else fits beside one repair.
- With the GitHub connector, the limit to listed repositories is Fireplace's own check, not GitHub's.
- The Pinecone connector can't delete a namespace. Fly.io says it can create an index, which setup now tries, but this is not tested yet.
- The dashboard loads whole graphs. That is fine for the examples, at about 70 nodes per API, but a large repository would need to load only the part being viewed.
- OpenRouter and GitHub webhooks are planned but not built.
