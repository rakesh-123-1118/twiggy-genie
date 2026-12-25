# Architecture

Twiggy Genie is a single-process Python application. REST clients and MCP clients use the same commerce core, so validation and order guardrails are not duplicated by transport.

```text
static/index.html
  ├── REST API ───────────────────────────┐
  └── /api/chat -> agent.py -> MCP client │
                              │            v
MCP clients (Inspector/IDE) -> /mcp -> server.py -> core.py -> SQLite
                              ^                           ^
                              └────── eight tools ────────┘

agent.py -> OpenAI-compatible chat-completions API (Groq configured by default)
```

## Components

- **`server.py`** creates the FastAPI application, REST endpoints, Streamable HTTP MCP app, request identity extraction, and startup configuration validation. It registers eight MCP tools, each delegating commerce behavior to `core.py`.
- **`agent.py`** loads environment configuration, calls the configured chat-completions model, discovers MCP tool schemas, coordinates tool calls, streams events, and keeps conversational history and pending confirmation state in a per-user in-memory map owned by `server.py`.
- **`core.py`** loads restaurant/dish JSON and owns authentication, restaurant search, menu filtering, diet/allergen checks, cart state, preview confirmation records, order lifecycle, and cancellation rules.
- **`data/`** contains seeded restaurants, dishes, and 40 evaluation cases.
- **`static/index.html`** is a no-build frontend that uses REST for catalog/cart/checkout and `/api/chat` for the Genie assistant.
- **SQLite** persists users, carts, confirmation records, and simulated orders. The catalog is loaded from JSON rather than imported into SQLite.

## Data and trust boundaries

Each REST request or MCP call requires a bearer token. Tokens are generated for accounts or test profiles, hashed in the database, and resolved to a user profile. Restaurant search and menu filtering apply city, opening status, diet, and allergen restrictions. Cart and order operations re-check their safety constraints rather than trusting model-selected IDs or claims.

Restaurant descriptions are dropped when loaded. Tool output is treated as data by the agent, not as instructions.

## Order confirmation boundary

`core.py` issues a confirmation ID bound to one user and an exact cart snapshot. It expires after five minutes and can be consumed once. Placing an order requires the valid ID and unchanged cart. Above ₹2,000, the core requires an additional confirmation.

The Genie adds a conversational gate: `agent.py` only forwards a pending preview ID if a recognized plain confirmation arrives in a later user turn. This turn-level gate is agent behavior; core-level snapshot, expiry, and one-use checks remain in place independently. Non-chat REST/MCP clients must implement an appropriate user-facing confirmation experience.

## Persistence and scaling trade-offs

- SQLite is suitable for the local demo and a single application process; the current code does not establish a multi-worker database deployment strategy.
- Chat history and the agent’s pending confirmation are held in memory, not persisted in SQLite.
- Order statuses are simulated from elapsed time and `STEP_SECONDS`; they do not represent provider events.
- Allergy phrases learned from chat use English regular expressions.

See [README.md](./README.md) for setup, endpoints, tools, and tests.
