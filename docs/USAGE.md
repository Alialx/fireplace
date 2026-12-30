# Usage guide

Set up Fireplace with the [README](../README.md) first. Run all commands from the repository root.

## Watch an API

Fireplace can check a specification on a schedule. The version it has when you add it is the one your code is expected to work with:

```sh
uv run python -m fireplace.monitor add OWNER/NAME https://api.example.com/openapi.yaml --provider example --every 24
uv run python -m fireplace.orchestrator.worker --once
uv run python -m fireplace.monitor list
```

The worker deletes workspaces that a stopped run left behind, checks what is due, then runs the queued jobs. Without `--once` it keeps running. A breaking change is only reported, until you ask for repairs. Finding the affected code uses the Claude API too, for less than a cent in a small repository:

```sh
uv run python -m fireplace.monitor repair OWNER/NAME           # this time
uv run python -m fireplace.monitor auto-repair OWNER/NAME on   # from now on
```

Repairs open pull requests and use the Claude API, within your spending limits.

To run the worker every hour, add a schedule from your own computer. It wakes the Sprite and lets it sleep again afterwards:

```sh
fly sprites automations create -s fireplace-gateway-main worker --cron '0 * * * *' \
  --exec --after sleep_if_woken --timeout 1h -- \
  bash -c 'cd ~/fireplace && uv run python -m fireplace.orchestrator.worker --once'
```

## Updating and removing

After updating Fireplace with `git pull`, run `uv sync` and `uv run python -m fireplace.setup` again. An update can add packages and database tables, and a repair may fail without them.

Deleting the Sprite deletes the database with it. Lessons from past repairs stay in Pinecone.

## GitHub access

The GitHub connector can reach every repository of the account that set it up. Fireplace's own code limits it to the ones you list. To let GitHub enforce that limit, use a GitHub App instead: set `GITHUB_APP_ID` and `GITHUB_APP_PRIVATE_KEY_PATH`.

## Run from your own computer

Outside a Sprite there are no connectors. To run repairs from your own computer, copy `.env.example` to `.env` and set a Sprites token, the URL of a PostgreSQL database, and your own keys. Then create the tables and check each connection with `uv run python -m fireplace.setup` and `uv run python -m fireplace.check`.

### Examples

These need [oasdiff](https://github.com/oasdiff/oasdiff), which the setup script installs. To see what the example API change breaks, with the tests run in a Sprite:

```sh
uv run python -m fireplace.detect examples/demo_consumer examples/demo_api/openapi.v1.yaml examples/demo_api/openapi.v2.yaml --simulate
```

Add `--agent` to let Claude read the code too, which `repair` and the worker always do when an API change breaks something. It uses the spending limits set in `.env`.

To repair the harder example, which has three breaking changes and a URL built at run time, and print the patch:

```sh
uv run python -m fireplace.repair examples/orders_consumer examples/demo_api/orders.v1.yaml examples/demo_api/orders.v2.yaml --local
# The same project in TypeScript
uv run python -m fireplace.repair examples/orders_consumer_ts examples/demo_api/orders.v1.yaml examples/demo_api/orders.v2.yaml --local
```

Add `--dry-run` to print the patch without opening a pull request, or `--export FILE` to also save the whole run as JSON. The file includes your source code.

Repairs use the Claude API, within the spending limits set in `.env`.

## Live dashboard

The dashboard shows recorded runs. To show live data for its two repositories, `fireplace-demo` (Python) and `fireplace-demo-ts` (TypeScript), list them in `FIREPLACE_PUBLIC_REPOSITORIES` in `.env`, and start the dashboard with `FIREPLACE_API_URL=http://127.0.0.1:8000`. The API has no login, so anyone who can reach it can read the code of the repositories listed there.
