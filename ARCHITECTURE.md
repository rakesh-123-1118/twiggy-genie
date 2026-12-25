# Architecture

Twiggy Genie is a single-process Python application. REST clients and MCP clients use the same commerce core, so validation and order guardrails are not duplicated by transport.

```text
static/index.html
  ├── REST API ───────────────────────────┐
  └── /api/chat -> agent.py -> MCP client │
                              │            v
MCP clients (Inspector/IDE) -> /mcp -> server.py -> core.py -> SQLite / Neon PostgreSQL
                              ^                           ^
                              └────── thirteen tools ─────┘

agent.py -> OpenAI-compatible chat-completions API (Groq configured by default)
```

## Components

- **`server.py`** creates the FastAPI application, protected REST endpoints, Streamable HTTP MCP app with host validation, request identity extraction, and startup configuration checks. It exposes the eight required ordering tools plus safe exact-menu search and cart-operation helpers.
- **`agent.py`** loads environment configuration, calls the configured chat-completions model, discovers MCP tool schemas, coordinates tool calls, streams events, and keeps conversational history and pending confirmation state in a per-user in-memory map owned by `server.py`. On provider failure, the deterministic fallback resolves restaurant/dish selections and cart quantities through safe MCP tools; lower-spice substitutions require a unique match or user choice.
- **`core.py`** loads restaurant/dish JSON and owns password/token authentication, profile updates, restaurant and dish-name search, derived food categories, diet/allergen/spice filters, cart state and same-restaurant substitutions, preview confirmation records, order history, order lifecycle, and cancellation rules. It uses SQLite for local development/tests and Neon-compatible PostgreSQL when `DATABASE_URL` is configured.
- **`data/`** contains seeded restaurants, dishes, and 40 evaluation cases.
- **`static/index.html`** is a no-build frontend that uses REST for catalog/cart/checkout and `/api/chat` for the Genie assistant.
- **Database** persists users, hashed active tokens, carts, confirmation records, and simulated orders. SQLite is the local/test default; hosted deployment uses PostgreSQL. The catalog is loaded from JSON rather than imported into the database.

## Data and trust boundaries

Each user-specific REST request or MCP call requires a bearer token. Tokens are generated for accounts or test profiles, hashed in the database, and resolved to a user profile. Login rotates the active token and logout revokes it. Restaurant search and menu filtering apply city, opening status, diet, allergen, Jain, and spice restrictions. Cart and order operations re-check their safety constraints rather than trusting model-selected IDs or claims.

Restaurant descriptions are dropped when loaded. Tool output is treated as data by the agent, not as instructions.

## Order confirmation boundary

`core.py` issues a confirmation ID bound to one user and an exact cart snapshot. It expires after five minutes and can be consumed once. Placing an order requires the valid ID and unchanged cart. The core requires a second confirmation when the order exceeds the user's budget or ₹2,000.

The Genie adds a conversational gate: `agent.py` only forwards a pending preview ID if a recognized plain confirmation arrives in a later user turn. This turn-level gate is agent behavior; core-level snapshot, expiry, and one-use checks remain in place independently. Non-chat REST/MCP clients must implement an appropriate user-facing confirmation experience.

## Persistence and scaling trade-offs

- SQLite is suitable for local development/tests. Render's free web service has ephemeral storage, so the hosted service requires PostgreSQL configured through `DATABASE_URL`.
- The free Render service and Neon Free compute can sleep when idle. Neon data persists, but the service may have a cold start and free-tier usage limits.
- Keep one application instance/worker for this deployment. The database is shared, but chat history and pending confirmations remain in process memory.
- Chat history and the agent’s pending confirmation are held in memory, not persisted in SQLite; logging out clears that per-user state.
- Order statuses are simulated from elapsed time and `STEP_SECONDS`; they do not represent provider events.
- Allergy phrases learned from chat use English regular expressions.
- Password reset is unavailable without an email delivery service.

See [README.md](./README.md) for setup, endpoints, tools, and tests.
