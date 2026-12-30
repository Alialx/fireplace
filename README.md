# Fireplace

An multi-agent system that maintains your software's external API integrations.

Connect a repository, Fireplace maps which code depends on which APIs, watch those APIs for changes, trace if a change breaks, test repairs in isolated workspaces, and opens a pull request with a verified fix. Fireplace never merges to main and only opens pull requests.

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

### Languages

| | Finds affected code | Repairs it |
| --- | --- | --- |
| Python | Yes | Yes |
| TypeScript, JavaScript, Go, Java, C#, Ruby, PHP | Yes | Not yet, only reports it |

A parser finds the functions and which of them call each other. Claude then reads the files that mention the API and says what each function requests and reads, and Fireplace drops any answer that the code doesn't support. Without Claude, or when the spending limit is reached, fixed rules do this part less accurately. Treat the result as a strong lead, not as proof that nothing else is affected.

Agents run in [Fly.io Sprites](https://docs.fly.io/sprites), and [Pinecone](https://docs.pinecone.io) provides hybrid search over past knowledge. PostgreSQL stores the graph and history, inside the same Sprite as Fireplace.

The [project brief](docs/PROJECT_BRIEF.md) covers the architecture, security model and dependencies in depth.

## Repository layout

```text
agent/      Specialist agent roles and shared contracts 
backend/    API, Orchestrator, runtime and memory interfaces, SQL schema 
web/        Dashboard 
deploy/     Setup script for a Sprite
examples/   A small API with a breaking change, and a project it breaks
docs/       Project brief and build log
```

## Try it yourself

The public dashboard is a demo. It shows recorded repair runs, has no sign-in, and can't connect to your repositories. To use Fireplace on your own code, clone this repository and set it up in your own Fly.io account, as described below. Your credentials, data and costs then stay in your own accounts.

Fireplace runs in one Sprite, together with its database. There is nothing to install except [flyctl](https://fly.io/docs/flyctl/install/), and your Claude, Pinecone and GitHub credentials stay in your Fly.io dashboard.

1. **Add three connectors.** In the Fly.io dashboard, open your organization's **Connectors**. Add Anthropic and Pinecone with an API key, and GitHub by signing in. Set the name prefix of all three to `fireplace-gateway-`. Don't use `fireplace-`, because the Sprites that run repository code would match it.
2. **Fork the example.** [fireplace-example](https://github.com/Alialx/fireplace-example) is a small bookshop that relies on eight made-up APIs. [This pull request](https://github.com/Alialx/fireplace-example/pull/1) is what Fireplace opened there.
3. **Create a token.** Fireplace uses it to create and delete the Sprites that test repairs:

   ```sh
   fly tokens create sprites --name fireplace --name-prefix fireplace- --expiry 720h
   ```

4. **Create the Sprite and open it:**

   ```sh
   fly sprites create fireplace-gateway-main --skip-console
   fly sprites console -s fireplace-gateway-main
   ```

5. **Set up Fireplace inside it.** The script asks for the token and the name of your fork, such as `you/fireplace-example`, installs everything and checks each connection:

   ```sh
   git clone https://github.com/Alialx/fireplace.git && cd fireplace
   bash deploy/setup-sprite.sh
   ```

6. **Repair it.** Here the Payments API changes. This opens a pull request in your fork. Add `--dry-run` to only print the patch:

   ```sh
   uv run python -m fireplace.repair you/fireplace-example --provider payments \
     examples/bookshop_api/payments.v1.yaml examples/bookshop_api/payments.v2.yaml
   ```

   The shipping, customers, inventory and exchange APIs have a breaking version too. The new catalogue version breaks nothing, so Fireplace leaves it alone.

A repair needs two more Sprites while it runs. The [spending limits](.env.example) for Claude are $0.10 per run and $1.00 in total.

The GitHub connector can reach every repository of the account that set it up. Fireplace's own code limits it to the ones you list. To let GitHub enforce that limit, use a GitHub App instead: set `GITHUB_APP_ID` and `GITHUB_APP_PRIVATE_KEY_PATH`.

Deleting the Sprite deletes the database with it. Lessons from past repairs stay in Pinecone.

After updating Fireplace with `git pull`, run `uv sync` and `uv run python -m fireplace.setup` again. An update can add packages and database tables, and a repair may fail without them.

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

The dashboard shows recorded runs. To show live data for the bookshop example, list it in `FIREPLACE_PUBLIC_REPOSITORIES` in `.env`, and start the dashboard with `FIREPLACE_API_URL=http://127.0.0.1:8000`. The API has no login, so anyone who can reach it can read the code of the repositories listed there.

Outside a Sprite there are no connectors. To run repairs from your own computer, copy `.env.example` to `.env` and set a Sprites token, the URL of a PostgreSQL database, and your own keys. Then create the tables and check each connection with `uv run python -m fireplace.setup` and `uv run python -m fireplace.check`.

### More commands

These need [oasdiff](https://github.com/oasdiff/oasdiff), which the setup script installs. To see what the example API change breaks, with the tests run in a Sprite:

```sh
uv run python -m fireplace.detect examples/demo_consumer examples/demo_api/openapi.v1.yaml examples/demo_api/openapi.v2.yaml --simulate
```

Add `--agent` to let Claude read the code too, which `repair` and the worker always do when an API change breaks something. It uses the spending limits set in `.env`.

To repair the harder example, which has three breaking changes and a URL built at run time, and print the patch:

```sh
uv run python -m fireplace.repair examples/orders_consumer examples/demo_api/orders.v1.yaml examples/demo_api/orders.v2.yaml --local
```

Add `--dry-run` to print the patch without opening a pull request, or `--export FILE` to also save the whole run as JSON. The file includes your source code.

Repairs use the Claude API, within the spending limits set in `.env`.

### Watch an API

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

## Licence

Fireplace is available under the [MIT License](LICENSE).
