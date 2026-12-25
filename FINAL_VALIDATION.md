# Twiggy Genie — Final Validation Report

**Validation scope:** local application, seeded restaurant/menu catalog, account flow, REST/MCP integration, provider configuration, and provider-outage ordering fallback. No restaurant or dish catalog records were changed.

## Results

| Area | Result | Evidence |
|---|---|---|
| Application startup and `/healthz` | **PASS** | Restarted latest app; local and LAN health checks returned HTTP 200 |
| Provider configuration diagnosis | **RATE-LIMITED** | Groq endpoint, configured model, and API-key presence verified without displaying the key; backend logs show provider HTTP 200 responses followed by HTTP 429 Too Many Requests |
| Restaurant name search and detail | **PASS** | REST integration tests and browser search |
| Dish name and food-category search | **PASS** | REST/MCP tests and browser search |
| Cuisine filters and empty states | **PASS** | Browser tests at desktop and mobile viewport sizes |
| Menu details and prices | **PASS** | Safe menu returned for the selected restaurant |
| Account signup and login | **PASS** | Browser and isolated API test |
| Evaluation-token protection | **PASS** | Disabled by default; production-auth test returned 404 |
| MCP host and origin validation | **PASS** | Unlisted host/origin rejected; local MCP integration passed |
| Cart, preview, confirmation, and simulated orders | **PASS** | End-to-end and confirmation-gate tests |
| Exact natural-language cart request | **PASS** | With provider failure simulated, `Choose Chaat Hub 1, Mysore Masala Dosa (Large). Add 2 quantities to my cart` added menu ID `D0025` × 2 through MCP; subtotal ₹686, delivery ₹40, total ₹726 |
| Follow-up quantity and spice selection | **PASS** | “Make it two” preserved quantity 2; “Change the dosa to less spicy” offered safe menu choices, and selecting a lower-spice option replaced the cart item while preserving quantity |
| Provider failure handling | **PASS** | Mocked timeout, malformed response, credential, rate-limit, and endpoint cases |
| Live 25-intent evaluation | **FAIL / provider-limited** | 25 completed; 6 passed, 19 failed, 0 constraint violations. Repeated provider rate limits prevented a meaningful full live evaluation; see `eval_results.json` |
| Live AI smoke test | **NOT VERIFIED in this run** | Not repeated after the evaluation encountered provider rate limits |
| Python and dashboard JavaScript syntax | **PASS** | Python compilation and extracted inline dashboard JavaScript syntax checks |

The evaluation averaged 0.24 tool calls and 0.236 seconds per intent; token prices were not configured, so estimated cost is unavailable. These aggregate results are not a reliable measure of model quality because most requests were rate-limited and used the provider-error path. The logs establish that the configured endpoint/model/key worked for prior requests; the observed outage was an upstream 429 rate limit, not a missing key or invalid model. Provider logs do not include response bodies, so they do not distinguish request-rate, token-rate, or account-quota limits. The app's restaurant and dish JSON files were left unchanged. Food categories are derived from dish names because the existing dish catalog has no category field.

## Test commands

Run from the project directory:

```powershell
py -m unittest test_database_adapter test_e2e test_agent_provider test_security test_dataset
py test_gate.py
```

The focused unittest suite passed (11 tests), including PostgreSQL adapter placeholder/row handling, cart/order safety, dataset checks, provider error handling, and authentication/session isolation. The scripted gate suite also passed, including the exact request, real backend cart totals, quantity follow-up, and lower-spice substitution. Python compilation and the inline dashboard JavaScript syntax check passed. A live provider smoke test was not rerun after the provider returned 429.

The latest app process is listening on `0.0.0.0:8000`. Open `http://127.0.0.1:8000` on this computer or `http://192.168.1.106:8000` from a device on the same LAN.

## Deployment and remaining limits

- `render.yaml` now selects the Free web plan with no disk and prompts for `DATABASE_URL`; the app retains SQLite locally and uses PostgreSQL when configured. No Neon connection or Render deployment was available for integration testing, and no public HTTPS URL was verified.
- The hosted database starts empty; the local SQLite file and its user records were intentionally left untouched.
- Render Free services sleep when idle and have ephemeral local filesystems. Neon Free persists database rows but scales compute to zero and has usage limits. Keep one worker and instance because chat state and pending confirmations remain in process memory.
- The PostgreSQL adapter was unit-tested without a live database. Neon connection, schema creation, and remote signup/cart/order persistence still need verification after a Neon project and secret are configured.
- Apply rate limits to public signup, login, and chat endpoints at the deployment edge.
- Restaurant orders, payments, and delivery are simulated; no live restaurant, payment processor, or courier is connected.
- Allergy phrase recognition is English-pattern based. External MCP clients still need their own user confirmation flow.

## Overall

The local dashboard, account flow, catalog search, MCP tools, deterministic ordering fallback, and simulated order safeguards passed their targeted checks. Live AI generation remains subject to the provider's 429 rate limit; retry the smoke test after the provider limit resets. This validates the local implementation, not a live Render deployment or production traffic/security review.
