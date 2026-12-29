# Fireplace

An open-source, self-hosted agent system that maintains your software's external API integrations.

Connect a repository, Fireplace maps which code depends on which APIs, watch those APIs for changes, trace if a change breaks, test repairs in isolated workspaces, and open a pull request with a verified fix. Fireplace never merges to main and only opens pull requests.

> **Status: early.** Fireplace can detect removed, renamed, moved and retyped response fields in a Python project, repair the code and open a pull request. It can also watch specifications on a schedule. The dashboard and other languages are still to come. See the [build log](docs/BUILD_LOG.md).

## How it works

| Component | Role |
| --- | --- |
| **Orchestrator** | Coordinates the agents and is the only part that writes to GitHub |
| **Cartographer** | Builds the integration graph from the codebase |
| **Sentinel** | Detects and classifies API specification changes |
| **Simulator** | Tests integration against the new contract |
| **Researcher** | Finds migration strategies in documentation and past repairs |
| **Repair agents** | Each try a different fix in a separate workspace |
| **Verifier** | Tests every fix in a clean workspace and selects one that passes |

If no fix passes, Fireplace reports the failure and opens no pull request.

Agents run in [Fly.io Sprites](https://docs.fly.io/sprites), and [Pinecone](https://docs.pinecone.io) provides hybrid search over past knowledge. Both sit behind interfaces, so that Docker and pgvector can be added later. PostgreSQL stores the graph and history.

The [project brief](docs/PROJECT_BRIEF.md) covers the architecture, security model and dependencies in depth.

## Repository layout

```text
agent/      Specialist agent roles and shared contracts 
backend/    API, Orchestrator, runtime and memory interfaces, SQL schema 
web/        Dashboard 
deploy/     Local PostgreSQL with Docker Compose
examples/   A small API with a breaking change, and a project it breaks
docs/       Project brief and build log
```

## Development

Python 3.12 or later, [uv](https://docs.astral.sh/uv/), Node.js and [pnpm](https://pnpm.io).

Run these from the repository root

```sh
uv sync
uv run pytest
uv run ruff check .
uv run mypy
uv run uvicorn fireplace.api.app:app --reload
```

In a second terminal, start the dashboard

```sh
cd web
pnpm install
pnpm dev
```

### Configuration

Copy `.env.example` to `.env` and fill in a PostgreSQL URL, a Pinecone key, a [Sprites](https://docs.fly.io/sprites) token and a Claude API key. To run PostgreSQL locally, set `POSTGRES_PASSWORD` and start it with:

```sh
docker compose --env-file .env -f deploy/docker-compose.yml up -d
```

Then create the tables and search index, and check each connection:

```sh
uv run python -m fireplace.setup
uv run python -m fireplace.check
```

The check sends one very short request to the Claude API. It never prints your keys.

#### Use connectors instead of keys

Fireplace can reach Claude and Pinecone through [Sprites connectors](https://docs.fly.io/sprites/concepts/connectors), which hold the keys for you:

1. In the Fly.io dashboard, open your organization's **Connectors**. Add Anthropic and Pinecone, and set the name prefix of both to `fireplace-gateway-`. Don't use `fireplace-`, because the Sprites that run repository code would match it.
2. Create the gateway Sprite with your own login: `fly sprites create fireplace-gateway-main --skip-console`
3. Set `FIREPLACE_GATEWAY_SPRITE=fireplace-gateway-main`. The Claude and Pinecone keys can now stay empty.

GitHub can use a connector too, instead of a GitHub App. Give it the same name prefix, then set:

```sh
FIREPLACE_GITHUB=connector
FIREPLACE_GITHUB_REPOSITORIES=OWNER/NAME,OWNER/OTHER
```

Pull requests then come from the account that set up the connector. That connection can reach every repository of the account, and only Fireplace's own code limits it to your list. A GitHub App is stricter, so it stays the default.

`fireplace.check` shows whether each service is reached by connector or by key. Creating the search index still needs a Pinecone key, one time.

### Try it

These need [oasdiff](https://github.com/oasdiff/oasdiff). To see what the example API change breaks, with the tests run in a Sprite:

```sh
uv run python -m fireplace.detect examples/demo_consumer examples/demo_api/openapi.v1.yaml examples/demo_api/openapi.v2.yaml --simulate
```

To repair the harder example, which has three breaking changes and a URL built at run time, and print the patch:

```sh
uv run python -m fireplace.repair examples/orders_consumer examples/demo_api/orders.v1.yaml examples/demo_api/orders.v2.yaml --local
```

To repair a GitHub repository that holds a copy of `examples/demo_consumer`, install your GitHub App on it and run:

```sh
uv run python -m fireplace.repair OWNER/NAME examples/demo_api/openapi.v1.yaml examples/demo_api/openapi.v2.yaml
```

Add `--dry-run` to print the patch without opening a pull request, or `--export FILE` to also save the whole run as JSON. The file includes your source code.

Repairs use the Claude API, within the spending limits set in `.env`.

### Run the agent on Fly.io

The agent can run on a temporary [Fly.io](https://fly.io) Machine that has no public address and is removed when it finishes. Choose your own app name, set it in `deploy/agent.fly.toml` and use it below. These commands are for Bash. In Git Bash on Windows, run `export MSYS_NO_PATHCONV=1` first.

```sh
APP=your-agent-app
fly apps create "$APP"
fly deploy . --config deploy/agent.fly.toml --build-only --push --image-label v1
```

Put `FIREPLACE_DATABASE_URL`, `SPRITES_TOKEN`, `PINECONE_API_KEY`, `ANTHROPIC_API_KEY` and `GITHUB_APP_ID` in a file outside the repository, one `NAME=VALUE` per line. Add `GITHUB_APP_PRIVATE_KEY_BASE64`, which is the App's private key file encoded as Base64 on one line. The database must be reachable from Fly.io. Store them as secrets, then delete the file:

```sh
fly secrets import --stage --app "$APP" < path/to/agent-secrets
```

Then run a repair. Leave out everything from `--` to only check the connections, and leave out `--dry-run` to open a pull request:

```sh
fly machine run --app "$APP" --rm --detach --vm-memory 512 \
  --file-secret /secrets/github.pem=GITHUB_APP_PRIVATE_KEY_BASE64 \
  -e GITHUB_APP_PRIVATE_KEY_PATH=/secrets/github.pem \
  -e ANTHROPIC_MODEL=claude-haiku-5-5 -e PINECONE_INDEX=fireplace \
  "registry.fly.io/$APP:v1" -- \
  python -m fireplace.repair OWNER/NAME examples/demo_api/openapi.v1.yaml examples/demo_api/openapi.v2.yaml --dry-run
fly logs --app "$APP"
```

### Watch an API

Fireplace can check a specification on a schedule. The version it has when you add it is the one your code is expected to work with:

```sh
uv run python -m fireplace.monitor add OWNER/NAME https://api.example.com/openapi.yaml --provider example --every 24
uv run python -m fireplace.orchestrator.worker --once
uv run python -m fireplace.monitor list
```

The worker checks what is due, then runs the queued jobs. Without `--once` it keeps running. A breaking change is only reported, until you ask for repairs:

```sh
uv run python -m fireplace.monitor repair OWNER/NAME           # this time
uv run python -m fireplace.monitor auto-repair OWNER/NAME on   # from now on
```

Repairs open pull requests and use the Claude API, within your spending limits.

To run the worker every hour on Fly.io, set up the agent as above and start a scheduled Machine. It only runs while there is work:

```sh
fly machine run --app "$APP" --name fireplace-worker --schedule hourly --restart no --detach --vm-memory 512 \
  --file-secret /secrets/github.pem=GITHUB_APP_PRIVATE_KEY_BASE64 \
  -e GITHUB_APP_PRIVATE_KEY_PATH=/secrets/github.pem \
  -e ANTHROPIC_MODEL=claude-haiku-5-5 -e PINECONE_INDEX=fireplace \
  "registry.fly.io/$APP:v1" -- python -m fireplace.orchestrator.worker --once
```

## Licence

Fireplace is available under the [MIT License](LICENSE).
