# Fireplace

A multi-agent system that maintains your software's external API integrations.

Fireplace maps which code depends on which APIs, watches those APIs for changes, traces what a change breaks, tests repairs in isolated workspaces and opens a pull request with a verified fix. It never merges to main.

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

| Language | Finds affected code | Repairs it | Needed for repairs |
| --- | --- | --- | --- |
| Python | Yes | Yes | `uv` lock file, `pytest`, `httpx` or `requests` |
| TypeScript, JavaScript | Yes | Yes | `npm` or `pnpm` lock file, Vitest or Jest, a single package |
| Go, Java, C#, Ruby, PHP | Yes | Not yet | |

Projects that can't be repaired are only reported. Detection can miss code, so treat its result as a strong lead, not as proof.

Agents run in [Fly.io Sprites](https://docs.fly.io/sprites), and [Pinecone](https://docs.pinecone.io) provides hybrid search over past knowledge. PostgreSQL stores the graph and history, inside the same Sprite as Fireplace.

More: [usage guide](docs/USAGE.md), [project brief](docs/PROJECT_BRIEF.md) and [build log](docs/BUILD_LOG.md).

## Repository layout

```text
agent/      Specialist agent roles and shared contracts 
backend/    API, Orchestrator, runtime and memory interfaces, SQL schema 
web/        Dashboard 
deploy/     Setup script for a Sprite
examples/   Small APIs with breaking changes, and projects they break
docs/       Usage guide, project brief and build log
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

The [usage guide](docs/USAGE.md) covers watching an API on a schedule, updating, GitHub access and running from your own computer.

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

## Licence

Fireplace is available under the [MIT License](LICENSE).
