# Twiggy Genie Restaurant

Twiggy Genie is a restaurant ordering demo with a FastAPI backend, a vanilla HTML/CSS/JavaScript restaurant dashboard, a configurable OpenAI-compatible conversational agent, and a Streamable HTTP MCP server exposing the required ordering tools plus safe menu/cart helpers.

The application is a local simulator. Restaurant, dish, and order data are not connected to a live restaurant, payment processor, or delivery provider.

## Architecture

```text
Browser (static/index.html)
  ├── REST requests ───────────────> FastAPI (server.py) ──> core.py ──> SQLite / Neon PostgreSQL
  └── Chat /api/chat ──────────────> agent.py
                                      ├── OpenAI-compatible LLM (configured for Groq)
                                      └── MCP client ──> /mcp ──> core.py

MCP clients (Inspector, Claude, Cursor, etc.) ──> /mcp ──> core.py
```

- `server.py` hosts FastAPI REST endpoints and mounts the MCP Streamable HTTP app.
- `agent.py` connects to the configured OpenAI-compatible chat-completions endpoint, obtains tool schemas from MCP, runs tool calls, and streams events back to the web UI.
- `core.py` contains shared authentication, restaurant/dish filtering, cart, order, and safety rules used by both REST and MCP.
- `data/restaurants.json`, `data/dishes.json`, and `data/intents.json` contain 120 restaurants, 3,000 dishes, and 40 evaluation intents. The supplied archive host did not resolve during this upgrade, so the existing catalog was preserved; its contents were not replaced or asserted as byte-for-byte verified against the archive.
- `static/index.html` is the dashboard; no frontend build step or JavaScript package manager is required.

## Technology

- **Backend:** Python, FastAPI, Uvicorn, Pydantic
- **Agent/MCP:** MCP Python SDK (`FastMCP`, `ClientSession`, Streamable HTTP)
- **LLM HTTP client:** HTTPX; provider configured as Groq using its OpenAI-compatible API
- **Configuration:** `python-dotenv` and environment variables
- **Storage:** SQLite locally/tests or Neon PostgreSQL when `DATABASE_URL` is configured; JSON files for catalog and eval data
- **Frontend:** vanilla HTML, CSS, and JavaScript with Lucide icons

`requirements.txt` lists the Python dependencies. The Dockerfile uses Python 3.12.

## AI agent and Groq

`agent.py` reads these variables from the environment or local `.env` file:

| Variable | Example value |
|---|---|
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` |
| `LLM_API_KEY` | Your Groq API key (keep private) |
| `LLM_MODEL` | `llama-3.3-70b-versatile` |

The server validates these settings at startup. The configured URL must use HTTPS and must not contain embedded credentials. Missing settings are logged by variable name, not value; the server remains available and supports limited deterministic English/Hindi/Kannada/Tamil menu and cart commands until the provider is configured. The model and base URL are configurable; the example values are not proof that an account has access to a model.

Provider failures are logged without provider response bodies or credentials. On rate limits and other provider failures, Genie can still resolve an explicitly selected restaurant and exact dish, add natural-language quantities to the existing cart, handle follow-up quantity changes, and offer verified lower-spice alternatives. Ambiguous menu choices are clarified before mutation; unsupported requests are not represented as successful AI answers.

The Genie system prompt directs the agent to use the tools rather than invent menu items or IDs, respect dietary/allergen and request constraints, ask a clarifying question when needed, and show a preview before an order. The agent maintains conversational history and a pending confirmation in process memory.

### Configure secrets

From the project directory:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set `LLM_API_KEY` in `.env` to your own Groq API key. Do not paste it into source files, commits, chat, logs, or screenshots. `.env` is listed in `.gitignore`; verify it remains untracked before sharing or deploying.

Leave `DATABASE_URL` blank for local SQLite. To use Neon locally, set it to the pooled PostgreSQL connection string in `.env`; keep that file private and untracked.

## Setup and run locally

Python 3.12 is the documented runtime (also used by the Dockerfile).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
python -m uvicorn server:app --host 0.0.0.0 --port 8000
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). From another device on the same network, use the computer's LAN IP and port 8000. Interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

The local `.env.example` enables evaluation-profile creation for a quick demo. Accounts can also be created or accessed from the dashboard. The evaluation-token endpoint is disabled by default unless `EVAL_TOKEN_ENABLED=true`; do not enable it on a public deployment.

## Render deployment

The root `render.yaml` configures the existing Docker app as a **Free** Render web service. Free Render services have an ephemeral filesystem and cannot use persistent disks, so production uses Neon PostgreSQL. SQLite remains the local/test database. The hosted Neon database starts empty; the local `genie.db` is not uploaded or changed.

1. Push the updated project and `render.yaml` to the GitHub branch connected to Render.
2. Create a free PostgreSQL project on [Neon](https://console.neon.tech/). In Neon, open **Connect**, select the database and role, enable the pooled connection option, and copy the connection string. Neon’s Free plan currently includes up to 1 GB per project and 100 compute-unit hours per project, requires no credit card, and scales idle compute to zero. Review its current limits before the hackathon.
3. In Render, choose **New → Blueprint**, connect the repository, and create the Blueprint from `render.yaml`. Confirm the web service plan is **Free** and that no disk or paid Render database is listed.
4. Enter the Neon connection string as `DATABASE_URL` and your provider key as `LLM_API_KEY` in Render’s secret/environment-variable prompt. Both values are deliberately unsynced in the Blueprint. Never put either credential in Git, this file, or chat. The Blueprint configures the Groq endpoint/model and keeps `EVAL_TOKEN_ENABLED=false`.
5. Wait for **Live**, then use Render’s assigned `https://<service-name>.onrender.com` URL. Check `https://<service-name>.onrender.com/healthz`; test signup/login, separate accounts and carts, menus, chat ordering, checkout, and `/mcp`. Test the URL from a separate device/network before calling it verified.

Render’s Free web services sleep after 15 minutes without traffic and can take about a minute to wake. Neon Free compute also suspends when idle; stored database records remain in Neon. Free services have usage limits and no production availability guarantee. The local SQLite database is not migrated: remote users will create new accounts in Neon.

The Dockerfile binds Uvicorn to `0.0.0.0` and Render’s `$PORT`. Its `127.0.0.1` MCP URL is an internal backend-to-itself connection within the container; browsers use relative API paths, not localhost. The dashboard, REST API, and MCP endpoint share the public HTTPS origin, so browser CORS is not needed and wildcard CORS should not be enabled. MCP DNS-rebinding protection allows Render’s hostname automatically. For a custom domain, add its hostname to `MCP_ALLOWED_HOSTS`; browser MCP clients that send an `Origin` also need the exact origin in `MCP_ALLOWED_ORIGINS`.

The Neon connection is checked by `/healthz`, and PostgreSQL schema creation runs at startup. Keep one Render instance/worker because chat history and pending confirmations remain in process memory; they are not stored in Neon. Apply edge rate limits to public signup, login, and chat endpoints. The Blueprint is configuration only—not proof of deployment or a live URL.

When evaluation-token access is enabled, the dashboard uses a local vegetarian Bengaluru test profile for the demo. When it is disabled (the default), the dashboard presents signup/sign-in and uses the account endpoints. Authenticated users can edit one delivery profile/address, view order history, refresh order status, and cancel eligible orders. Sign-out revokes the active bearer token. Password reset is not enabled because no verified email delivery service is configured.

## Restaurant ordering workflow

1. The dashboard obtains a test bearer token and loads restaurants and the selected restaurant’s safe menu.
2. The user can add dishes and set quantities. Dish cards increment existing quantities; the backend's set-quantity endpoint treats quantity as a value, and quantity `0` removes an item.
3. For conversational ordering, the browser sends text and its selected response language to `POST /api/chat`. Genie searches safe menu data and adds only one exact match; it asks which restaurant or variant the user wants when a request is ambiguous. Cart changes use the same user cart as the REST dashboard and refresh it immediately.
4. Checkout creates a preview containing the exact cart snapshot and a per-user confirmation ID. The ID expires after five minutes and is single-use.
5. In chat, the agent only submits the previewed confirmation on a plain confirmation in a later turn. The REST dashboard uses a browser confirmation dialog before submitting its preview.
6. Orders are simulated locally. Their status progresses through the configured lifecycle; eligible early orders can be cancelled.

The dashboard also offers food-type, Jain, and spice filters. Profile allergens are always excluded from search/menu/cart results. Optional latitude/longitude in the profile are used for approximate distance-based ETA.

Safety rules in `core.py` validate restaurant city/open status, diet, allergens, cart restaurant consistency, quantity bounds, and the preview snapshot. Orders above the user's budget or ₹2,000 require a second confirmation.

## REST API

All user-specific REST endpoints require `Authorization: Bearer <token>`.

| Method and path | Function |
|---|---|
| `GET /` | Serve the dashboard |
| `GET /healthz` | Liveness/readiness check |
| `POST /api/eval/token` | Create an evaluation/test token |
| `POST /api/signup` | Create a password-based account |
| `POST /api/login` | Authenticate a password-based account |
| `DELETE /api/session` | Revoke the current bearer token and clear in-memory chat state |
| `GET /api/profile` | Read the authenticated user's delivery and food preferences |
| `PUT /api/profile` | Update profile/address after validating current cart safety |
| `POST /api/chat` | Stream conversational agent events |
| `GET /api/restaurants` | Search eligible restaurants and dishes by name; supports cuisine, category, diet, price, rating, and ETA filters |
| `GET /api/restaurants/{rid}` | Read restaurant details and safe menu item count |
| `GET /api/restaurants/{rid}/menu` | Get eligible dishes for a restaurant |
| `GET /api/cart` | Read the current user’s cart |
| `POST /api/cart` | Set a dish quantity; `0` removes it |
| `POST /api/cart/add` | Add to a dish quantity without replacing the existing quantity |
| `DELETE /api/cart` | Clear the current user’s cart |
| `GET /api/orders` | List only the authenticated user's simulated orders |
| `POST /api/orders/preview` | Create an order preview and confirmation ID |
| `POST /api/orders` | Place the previewed order |
| `GET /api/orders/{oid}` | Track an order |
| `POST /api/orders/{oid}/cancel` | Cancel an eligible order |

## MCP tools

The Streamable HTTP MCP endpoint is `http://127.0.0.1:8000/mcp` locally and `https://<service-name>.onrender.com/mcp` after deployment. Provide the user’s bearer token in the `Authorization` header. It includes the required eight commerce tools and additional exact-menu search, additive-cart, same-restaurant substitution, clear-cart, and order-history helpers used by conversational ordering.

| Tool | Function |
|---|---|
| `search_restaurants` | Search open restaurants in the authenticated user’s city with cuisine, dietary, price, rating, ETA, and spice filters |
| `get_menu` | Return dishes safe for the user at a selected restaurant |
| `search_menu_items` | Find safe exact or partial menu matches for conversational ordering |
| `add_to_cart` | Set a dish quantity; `0` removes the dish |
| `add_cart_item` | Add/increment quantity for a uniquely matched menu item |
| `replace_cart_item` | Replace a cart item with another safe item from the same restaurant, preserving quantity |
| `view_cart` | Return cart items, subtotal, delivery fee, grand total, ETA, and warnings |
| `clear_cart` | Clear the authenticated user's cart on explicit request |
| `preview_order` | Validate the cart and create a time-limited, user-bound confirmation ID |
| `place_order` | Place the order using the confirmation ID; enforces snapshot, expiry, one-use, and high-value checks |
| `track_order` | Return simulated status for an order belonging to the caller |
| `list_orders` | List the authenticated user's simulated orders, newest first |
| `cancel_order` | Cancel an order while it is in an eligible early state |

MCP Inspector can connect to `/mcp` using Streamable HTTP and the same bearer token.

## Storage and configuration

- Without `DATABASE_URL`, SQLite defaults to `genie.db` in the process working directory. Set `DB` to change its path; `DB=:memory:` forces SQLite for isolated tests.
- When `DATABASE_URL` is set, the app uses PostgreSQL through Psycopg and initializes the user, profile, cart, confirmation, and order tables if needed. Render requires this setting so it cannot silently fall back to its ephemeral filesystem.
- Restaurant/menu catalog and evaluation data remain JSON in both modes.
- `IGNORE_HOURS=1` is available for tests that should not depend on restaurant opening hours.
- `STEP_SECONDS` configures the simulated order-state progression (default: 30 seconds).
- MCP URL for the agent defaults to `http://127.0.0.1:8000/mcp`; `MCP_URL` can override it.

## Tests and evaluation

Run local regression checks from the project directory:

```powershell
python .\test_database_adapter.py
python .\test_e2e.py
python .\test_gate.py
python .\test_agent_provider.py
python .\test_security.py
python .\test_dataset.py
python .\test_llm_smoke.py
```

- `test_e2e.py` starts an isolated server and checks MCP tool inventory, commerce filters, user-scoped order history, and confirmation/cart safeguards.
- `test_gate.py` uses scripted models to verify order confirmation, selected-language instructions, exact-menu guards, and deterministic fallback cart operations; it does not require a real provider call.
- `test_agent_provider.py` checks successful OpenAI-compatible responses and sanitized timeout, malformed-response, credential, rate-limit, and endpoint errors without making provider requests.
- `test_security.py` confirms the app starts without provider credentials, evaluation-token issuance is disabled by default, password accounts work, profile edits are validated, logout revokes tokens, and users remain isolated.
- `test_dataset.py` checks the expected row counts, unique IDs, restaurant references, and safety fields.
- `test_llm_smoke.py` requires configured LLM credentials and checks for a text response, an actual model-generated tool-call response, and execution of that call through a temporary MCP server.
- `evals.py [count]` runs cases from `data/intents.json` against a running server and configured LLM. In PowerShell, set `IGNORE_HOURS` before starting both the server and eval process if needed:

```powershell
$env:IGNORE_HOURS = "1"
python -m uvicorn server:app --host 0.0.0.0 --port 8000
```

In another terminal:

```powershell
$env:IGNORE_HOURS = "1"
python .\evals.py 25
```

The evaluation script writes per-intent results and aggregate success rate, safety violations, average tool calls, latency, and estimated token cost to `eval_results.json`. Set `PRICE_IN` and `PRICE_OUT` (USD per million tokens) to calculate a cost estimate; otherwise the report records cost as unavailable. Evaluation runs use the configured live LLM and may incur provider usage.

The current validation evidence is recorded in [FINAL_VALIDATION.md](./FINAL_VALIDATION.md).

## Limitations and deployment cautions

- Orders, payment, restaurant acceptance, and delivery are simulated; no live restaurant, payment, or courier service is integrated.
- Password reset is unavailable until an email delivery provider is configured.
- The checked-in JSON catalog has the expected 120/3,000/40 row counts, but the official archive could not be downloaded or source-verified in this environment because its host failed DNS resolution. No substitute data was introduced.
- Dish safety can only enforce the allergen and diet metadata present in the dataset; the current dish records do not include complete ingredient lists or cross-contamination guarantees.
- Chat history and pending agent confirmation state are stored in process memory. They do not survive restart or coordinate across multiple workers; this design is intended for a single process.
- Evaluation-token access is intended only for local demos. Keep it disabled in production and use the dashboard's signup/sign-in flow.
- Apply rate limits to public signup, login, and chat endpoints at the deployment edge before opening the service to untrusted traffic.
- Chat allergy phrase detection in `core.py` is English-pattern based.
- External MCP clients receive the tools but must provide their own user-facing confirmation flow.
- Restaurant descriptions are discarded when data is loaded; their content is not returned to the agent.
- Review deployment security before exposing this server publicly. Add custom MCP hosts and browser origins to the corresponding allow-list settings; keep evaluation-token access disabled in production.
- The Dockerfile copies the build context into the image. Do not include `.env` in a Docker build context or image; use deployment secret injection and ensure the build context excludes local secrets.
