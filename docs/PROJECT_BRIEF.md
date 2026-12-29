# Fireplace project brief

Fireplace is an open-source, self-hosted system that maintains a repository's external API integrations. It maps how code depends on external APIs, detects changes to those APIs, works out which code is affected, tries repairs in isolated workspaces, and opens a pull request with a verified fix.

This document describes the intended architecture and its dependencies. Parts marked as planned are not built yet.

## Problem

External APIs, SDKs and services change constantly, and a breaking change can silently disrupt an integration. Developers then have to find the affected integrations, trace them through the codebase, understand the change, research a migration, update the code and test it. Many teams discover the problem only through a failed build or a production error.

## Principles

- **Developers decide.** Fireplace opens pull requests and never merges to main.
- **Evidence over opinion.** Whether a repair passes is decided by commands such as tests, linters and type checks, never by a model.
- **Honest failure.** If no repair passes, Fireplace reports that and opens no pull request.
- **Untrusted by default.** Repository code, API specifications, documentation and model output are all treated as untrusted input.
- **No lock-in to the repository.** Connected repositories don't adopt a framework or change their structure.
- **Replaceable services.** Execution and semantic memory sit behind interfaces.

## System overview

```mermaid
flowchart TB
    Dev[Developer] --> Web[Dashboard: Next.js and Cytoscape.js]
    Web --> API[API: FastAPI]
    GH[GitHub] -. webhooks, planned .-> API
    API --> DB[(PostgreSQL: graph, history, job queue)]
    Orch[Orchestrator worker] --> DB
    Orch --> Mem[Semantic memory: Pinecone]
    Orch -- branches and pull requests --> GH
    Orch --> RT[Runtime interface: Sprites]
    subgraph WS[Isolated workspaces]
        Cart[Cartographer]
        Sent[Sentinel]
        Sim[Simulator]
        Res[Researcher]
        Rep[Repair agents]
        Ver[Verifier]
    end
    RT --> WS
    Sent -- allowlisted --> Specs[API specifications]
    WS -- credential kept outside --> LLM[Models: Claude API]
```

| Component | Location | Responsibility |
| --- | --- | --- |
| API | `backend/src/fireplace/api` | Will serve the dashboard and receive GitHub webhooks. Only has a health check so far |
| Orchestrator | `backend/src/fireplace/orchestrator` | Schedules jobs, stores results, updates the graph, opens pull requests |
| Integration graph | `backend/src/fireplace/graph` | Stores and traverses dependencies |
| Runtime | `backend/src/fireplace/runtime` | Creates, forks and destroys workspaces |
| Memory | `backend/src/fireplace/memory` | Hybrid retrieval of past knowledge |
| GitHub | `backend/src/fireplace/github` | GitHub App authentication and all GitHub writes |
| Agent roles | `agent/src/fireplace_agent` | Cartographer, Sentinel and Simulator, and the shared contracts |
| Dashboard | `web` | Graph exploration, change impact and repair history |

## How a change becomes a pull request

1. Sentinel fetches a registered OpenAPI specification and compares it with the last stored version.
2. Breaking changes are recorded and an investigation is opened for the repository at a fixed commit.
3. The Orchestrator walks the integration graph from the changed operation or field to the modules and functions that depend on it. If nothing is affected, the investigation closes as `no_impact`.
4. Simulator generates regression scenarios and runs the existing integration against a mock of the new contract.
5. Researcher combines API documentation, code context and past repairs into distinct migration strategies.
6. Each strategy goes to a separate Repair agent in its own workspace, which returns a patch and an explanation.
7. Verifier applies each patch in a clean workspace and runs the checks.
8. The Orchestrator commits the selected patch to a new branch and opens a pull request, or records why nothing passed.

## Orchestrator

The Orchestrator is the only component that writes to the graph or to GitHub. Agents return typed results, which it validates before storing.

Work is held in a PostgreSQL job queue, no separate message broker is needed. Workers claim jobs with `FOR UPDATE SKIP LOCKED` and hold a time-limited lease. If a worker dies, the lease expires and the job can be retried. Each job has an idempotency key, and each investigation has one branch name, so a retry can't open a second pull request.

One installation manages many repositories. Each has its own graph, API registrations and monitoring schedule. Workspaces are created when there is work, so no agent runs permanently for each repository.

## Specialist agents

The Orchestrator calls each role directly and gets typed results back. The contracts are Pydantic models in [`contracts.py`](../agent/src/fireplace_agent/contracts.py).

Cartographer, Sentinel and Simulator only parse text, so they run beside the Orchestrator. Researcher and Repair call a model from the Orchestrator, which keeps the key out of workspaces, and carry out their file edits and test runs in a workspace. Repository code only ever executes in a workspace.

### Cartographer

Builds and updates the graph. Tree-sitter parses the source, and language-specific rules match SDK and HTTP calls to operations in the registered specifications. Package manifests and lockfiles supply SDK versions. A model is consulted only for calls the rules can't resolve, such as URLs assembled at runtime, and those edges carry a lower confidence. After a push, only changed files and their dependents are analysed again.

### Sentinel

Fetches registered specifications on each repository's schedule and compares versions with `oasdiff`, which classifies changes as breaking or non-breaking. Every distinct version is kept, so a comparison can be repeated.

Sentinel sees only what a specification declares. Changes in behaviour that leave the specification untouched, and APIs without one, are outside its reach.

### Simulator

Compares the old and new contracts, identifies incompatible request and response structures, and generates regression scenarios. It serves a mock of the new contract and runs the existing integration against it, which separates changes that really break the code from those that only might.

### Researcher

Retrieves API documentation, relevant code, and earlier successful and failed repairs from semantic memory, then proposes distinct strategies. For a removed response field, these could be:

- use a newly introduced field;
- add a compatibility adapter;
- refactor the affected internal data model.

### Repair agents

Each works on one strategy in its own workspace, forked from the same checkpoint. It can edit code and run tests there, and returns a patch with an explanation. How many run at once is a setting, because it depends on the runtime's capacity.

### Verifier

Never reuses a Repair agent's workspace. For each patch it:

1. forks a clean workspace at the investigation's commit;
2. runs the repository's checks before the patch, to record failures that already existed;
3. applies the patch and runs tests, linting, type checks and the Simulator's scenarios;
4. rejects patches that delete, skip or weaken tests, or that change unrelated files;
5. compares the results with the baseline.

A model may rank patches that passed, but can't promote one that failed. The `Verdict` contract and a database constraint both enforce this.

## Integration Graph

The graph is stored in PostgreSQL as nodes and typed edges, and is scoped to one repository.

**Nodes:** repository, provider, endpoint, field, package, module, function, change, repair, test, incident.

| Edge | Example |
| --- | --- |
| `uses` | Repository uses a provider |
| `contains` | Provider contains an endpoint |
| `calls` | Module calls an endpoint |
| `depends_on` | Function depends on a response field |
| `affects` | API change affects a function |
| `resolves` | Repair resolves a change |
| `validates` | Test validates a repair |

Each edge records its confidence and, where relevant, the commit, file and line it came from. Edges also have a validity period. When a relationship disappears its edge is closed, not deleted, so the dashboard can show the graph at an earlier time.

Impact analysis walks from the changed node to its dependents. The confidence of a path is limited by its weakest edge.

The schema is in [`0001_initial.sql`](../backend/migrations/0001_initial.sql).

## Semantic memory

Semantic memory stores API documentation, code context, past changes and their impact, repair attempts, migration strategies and test results. It answers "have we seen something like this?" and is never the authority on structure, which stays in the graph.

**Hybrid search.** Technical queries mix meaning with exact names such as `customer.default_source`, which dense embeddings alone can miss. In Pinecone, one document index holds a BM25 full-text field and a dense embedding field. A single request scores both and merges them with [reciprocal rank fusion](https://docs.pinecone.io/guides/search/hybrid-search).

**Namespaces.** Each repository's private code context has its own namespace. Generalised lessons go to a shared namespace for the installation, after code, repository names and other identifying details are removed. A repository can opt out of sharing. A Pinecone search targets one namespace, so Fireplace searches each one separately, for lessons and for code. Lessons never leave the installation's own index.

**Rebuilding.** A Pinecone index's schema is fixed at creation, so PostgreSQL keeps the source text of every record. That would also make it possible to move to pgvector, which is planned. There, PostgreSQL full-text search supplies the keyword ranking.

## Execution runtime

The `Runtime` interface has six operations: `create`, `exec`, `write_file`, `checkpoint`, `fork` and `destroy`.

### Fly.io Sprites

[Sprites](https://docs.fly.io/sprites) are persistent, isolated Linux environments. Each repository has a base Sprite with its dependencies installed and a checkpoint of that state. Every job runs in a fork of the checkpoint, which avoids reinstalling dependencies and gives each job the same starting point. Forks are deleted when the job ends.

Platform behaviour that shapes the design:

- A checkpoint saves files and service definitions, not memory or running processes.
- One command over HTTP can run for at most 10 minutes, so longer work is split into resumable steps.
- Background processes don't keep a Sprite awake. Long steps need an open session or a keep-awake lease.
- Plans limit how many Sprites can exist or run at once, so concurrency is configurable.
- Fireplace targets Sprites 2, which runs in Virginia, USA. Installations with data residency requirements will need the Docker runtime.

### Docker (planned)

For ordinary self-hosting. Checkpoints are committed images and forks are new containers. Containers share the host's kernel, so this isolates less strongly than Sprites and suits repositories the operator trusts.

## Security

- **GitHub access:** only the Orchestrator holds GitHub App credentials, and uses short-lived installation tokens. The App needs read access to metadata and write access to contents and pull requests. Workspaces never receive a write token.
- **Network:** workspaces can reach only an allowlist, such as package registries, registered specifications and the model endpoint. Sprites enforce it outside the virtual machine. An allowlist limits destinations, not what is sent to them, so it is kept narrow.
- **Provider credentials:** the keys for Claude and Pinecone stay outside workspaces. With Sprites, calls can pass through connectors that add the key. One gateway Sprite is set aside for this. It never runs repository code, and workspaces are refused by the connectors' access policy.
- **Prompt injection:** text in code, specifications or documentation can try to steer an agent. Agents have no write credentials, their output is validated, patches are checked in a clean workspace, and a person reviews the result.
- **Specification URLs:** requests to private and link-local addresses are refused, and response size and time are limited.
- **Webhooks (planned):** signatures must be checked before a payload is used.
- **Data shared with providers:** code excerpts go to the configured model provider, and code context to Pinecone when it is enabled. With Sprites, the repository itself runs on Fly.io.

## GitHub pull requests

Each pull request has a dedicated branch and includes the original API change, affected code paths, the repair and its reasoning, alternatives that were tried, and verification results including failures that existed before the patch. If the base branch has moved, the patch is verified again before the pull request is opened.

## Dashboard

- **Dependency Explorer:** providers and endpoints, expandable to modules and functions, with filters for provider, severity and integration health.
- **Change Impact:** a detected change with its affected code paths, dependency chain, severity and confidence.
- **Repair History:** past changes, attempted and successful repairs, comparisons between strategies, and the graph over time.

Cytoscape.js draws the graph. The API returns only the part being viewed, so large repositories stay usable.

## Onboarding a repository

1. Deploy a Fireplace instance.
2. Install the GitHub App and select repositories.
3. Cartographer scans the code and builds the initial graph.
4. Register specifications, using those Fireplace discovers or URLs supplied by hand.
5. Set a monitoring schedule.
6. Enable autonomous repairs. Until then, Fireplace only reports changes and their impact.

## Deployment options

- **Docker Compose:** local and self-hosted installations.
- **Fly.io:** hosted API, worker and dashboard, with Sprites for execution.
- **Kubernetes:** larger teams with many repositories.

The API, worker and dashboard are separate processes in all three.

## Dependencies

### Services

| Service | Purpose | Required | Alternative |
| --- | --- | --- | --- |
| PostgreSQL | Graph, history and job queue | Yes | Supabase or any PostgreSQL host |
| Fly.io Sprites | Isolated execution | Yes | Docker (planned) |
| Pinecone | Semantic memory | Yes | pgvector (planned) |
| Claude API | Model access | Yes | OpenRouter (planned) |
| GitHub App | Repository access and pull requests | Yes | A Sprites connector |

### Backend and agents: Python 3.12 or later

| Package | Purpose |
| --- | --- |
| FastAPI, Uvicorn | HTTP API |
| Pydantic, pydantic-settings | Contracts and configuration |
| psycopg | PostgreSQL access |
| anthropic | Claude API client |
| HTTPX | Sprites, GitHub and specification requests |
| PyJWT | GitHub App authentication |
| pinecone | Pinecone client |
| tree-sitter and its Python grammar | Code analysis |
| PyYAML | Reading OpenAPI documents |
| oasdiff (command-line tool) | Specification comparison |
| uv, pytest, Ruff, mypy | Development |

### Dashboard: Node.js

| Package | Purpose |
| --- | --- |
| Next.js, React | Web application |
| Cytoscape.js | Graph visualisation |
| TypeScript, pnpm | Development |

Exact versions are pinned in `uv.lock` and `web/pnpm-lock.yaml`.
