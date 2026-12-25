# Twiggy Genie Restaurant

Twiggy Genie is a restaurant ordering demo with a FastAPI backend, a vanilla HTML/CSS/JavaScript restaurant dashboard, a Groq-compatible conversational agent, and a Streamable HTTP MCP server exposing eight ordering tools.

The application is a local simulator. Restaurant, dish, and order data are not connected to a live restaurant, payment processor, or delivery provider.

## Architecture

```text
Browser (static/index.html)
  ├── REST requests ───────────────> FastAPI (server.py) ──> core.py ──> SQLite
  └── Chat /api/chat ──────────────> agent.py
                                      ├── OpenAI-compatible LLM (configured for Groq)
                                      └── MCP client ──> /mcp ──> core.py

MCP clients (Inspector, Claude, Cursor, etc.) ──> /mcp ──> core.py
```

- `server.py` hosts FastAPI REST endpoints and mounts the MCP Streamable HTTP app.
- `agent.py` connects to the configured OpenAI-compatible chat-completions endpoint, obtains tool schemas from MCP, runs tool calls, and streams events back to the web UI.
- `core.py` contains shared authentication, restaurant/dish filtering, cart, order, and safety rules used by both REST and MCP.
- `data/restaurants.json` and `data/dishes.json` are the seeded catalog. `data/intents.json` contains LLM evaluation cases.
- `static/index.html` is the dashboard; no frontend build step or JavaScript package manager is required.

## Technology

- **Backend:** Python, FastAPI, Uvicorn, Pydantic
- **Agent/MCP:** MCP Python SDK (`FastMCP`, `ClientSession`, Streamable HTTP)
- **LLM HTTP client:** HTTPX; provider configured as Groq using its OpenAI-compatible API
- **Configuration:** `python-dotenv` and environment variables
- **Storage:** SQLite for users, carts, confirmation records, and simulated orders; JSON files for catalog and eval data
- **Frontend:** vanilla HTML, CSS, and JavaScript with Lucide icons

`requirements.txt` lists the Python dependencies. The Dockerfile uses Python 3.12.

## AI agent and Groq

`agent.py` reads these variables from the environment or local `.env` file:

| Variable | Example value |
|---|---|
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` |
| `LLM_API_KEY` | Your Groq API key (keep private) |
| `LLM_MODEL` | `llama-3.3-70b-versatile` |

The server validates these settings at startup. The configured URL must use HTTPS and must not contain embedded credentials. Missing settings produce a startup error that lists variable names, not values. The model and base URL are configurable; the example values are not proof that an account has access to a model.

The Genie system prompt directs the agent to use the tools rather than invent menu items or IDs, respect dietary/allergen and request constraints, ask a clarifying question when needed, and show a preview before an order. The agent maintains conversational history and a pending confirmation in process memory.

### Configure secrets

From the project directory:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set `LLM_API_KEY` in `.env` to your own Groq API key. Do not paste it into source files, commits, chat, logs, or screenshots. `.env` is listed in `.gitignore`; verify it remains untracked before sharing or deploying.

## Setup and run locally

Python 3.12 is the documented runtime (also used by the Dockerfile).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

The dashboard currently creates a test profile using `/api/eval/token` (vegetarian, Bengaluru). It does not currently present the signup/login forms as its authentication flow. Signup and login REST endpoints are available separately.

## Restaurant ordering workflow

1. The dashboard obtains a test bearer token and loads restaurants and the selected restaurant’s safe menu.
2. The user can add dishes and set quantities. The backend treats quantity as a value; quantity `0` removes an item.
3. For conversational ordering, the browser sends text to `POST /api/chat`. The agent obtains MCP tools, calls them as needed, and streams tool/reply events.
4. Checkout creates a preview containing the exact cart snapshot and a per-user confirmation ID. The ID expires after five minutes and is single-use.
5. In chat, the agent only submits the previewed confirmation on a plain confirmation in a later turn. The REST dashboard uses a browser confirmation dialog before submitting its preview.
6. Orders are simulated locally. Their status progresses through the configured lifecycle; eligible early orders can be cancelled.

Safety rules in `core.py` validate restaurant city/open status, diet, allergens, cart restaurant consistency, quantity bounds, and the preview snapshot. Orders above ₹2,000 require a second confirmation.

## REST API

All user-specific REST endpoints require `Authorization: Bearer <token>`.

| Method and path | Function |
|---|---|
| `GET /` | Serve the dashboard |
| `POST /api/eval/token` | Create an evaluation/test token |
| `POST /api/signup` | Create a password-based account |
| `POST /api/login` | Authenticate a password-based account |
| `POST /api/chat` | Stream conversational agent events |
| `GET /api/restaurants` | Search eligible restaurants; supports cuisine, diet, price, rating, and ETA filters |
| `GET /api/restaurants/{rid}/menu` | Get eligible dishes for a restaurant |
| `GET /api/cart` | Read the current user’s cart |
| `POST /api/cart` | Set a dish quantity; `0` removes it |
| `POST /api/orders/preview` | Create an order preview and confirmation ID |
| `POST /api/orders` | Place the previewed order |
| `GET /api/orders/{oid}` | Track an order |
| `POST /api/orders/{oid}/cancel` | Cancel an eligible order |

## MCP tools

The Streamable HTTP MCP endpoint is `http://127.0.0.1:8000/mcp`. Provide the user’s bearer token in the `Authorization` header.

| Tool | Function |
|---|---|
| `search_restaurants` | Search open restaurants in the authenticated user’s city with cuisine, dietary, price, rating, ETA, and spice filters |
| `get_menu` | Return dishes safe for the user at a selected restaurant |
| `add_to_cart` | Set a dish quantity; `0` removes the dish |
| `view_cart` | Return cart items, total, ETA, and warnings |
| `preview_order` | Validate the cart and create a time-limited, user-bound confirmation ID |
| `place_order` | Place the order using the confirmation ID; enforces snapshot, expiry, one-use, and high-value checks |
| `track_order` | Return simulated status for an order belonging to the caller |
| `cancel_order` | Cancel an order while it is in an eligible early state |

MCP Inspector can connect to `/mcp` using Streamable HTTP and the same bearer token.

## Storage and configuration

- SQLite defaults to `genie.db` in the process working directory. Set `DB` to change the database path; use `DB=:memory:` for isolated tests.
- SQLite tables store user credentials/profile/cart, confirmation snapshots, and orders. Catalog and evaluation data remain JSON.
- `IGNORE_HOURS=1` is available for tests that should not depend on restaurant opening hours.
- `STEP_SECONDS` configures the simulated order-state progression (default: 30 seconds).
- MCP URL for the agent defaults to `http://127.0.0.1:8000/mcp`; `MCP_URL` can override it.

## Tests and evaluation

Run local regression checks from the project directory:

```powershell
python .\test_e2e.py
python .\test_gate.py
python .\test_llm_smoke.py
```

- `test_e2e.py` starts an isolated server and checks MCP tool inventory and confirmation/cart safeguards.
- `test_gate.py` uses a scripted model to verify the agent’s previous-turn confirmation gate; it does not require a real provider call.
- `test_llm_smoke.py` requires configured LLM credentials and checks for a text response, an actual model-generated tool-call response, and execution of that call through a temporary MCP server.
- `evals.py [count]` runs cases from `data/intents.json` against a running server and configured LLM. In PowerShell, set `IGNORE_HOURS` before starting both the server and eval process if needed:

```powershell
$env:IGNORE_HOURS = "1"
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

In another terminal:

```powershell
$env:IGNORE_HOURS = "1"
python .\evals.py 40
```

The evaluation script writes `eval_results.json`.

The current validation evidence is recorded in [FINAL_VALIDATION.md](./FINAL_VALIDATION.md).

## Limitations and deployment cautions

- Orders, payment, restaurant acceptance, and delivery are simulated; no live restaurant, payment, or courier service is integrated.
- Chat history and pending agent confirmation state are stored in process memory. They do not survive restart or coordinate across multiple workers; this design is intended for a single process.
- The dashboard uses an evaluation-token profile rather than its signup/login endpoints. Do not treat this frontend path as production account authentication.
- Chat allergy phrase detection in `core.py` is English-pattern based.
- External MCP clients receive the tools but must provide their own user-facing confirmation flow.
- Restaurant descriptions are discarded when data is loaded; their content is not returned to the agent.
- Review deployment security before exposing this server publicly. The current MCP setup disables DNS-rebinding protection, and the evaluation-token endpoint should not be exposed as a production authentication method.
- The Dockerfile copies the build context into the image. Do not include `.env` in a Docker build context or image; use deployment secret injection and ensure the build context excludes local secrets.
