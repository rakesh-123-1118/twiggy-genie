"""Run the server first. Usage: python evals.py [count]"""
import asyncio, json, os, sys, time, httpx
from datetime import datetime, timezone
from pathlib import Path
import agent, core

BASE = os.getenv("BASE", "http://127.0.0.1:8000")

async def run(i):
    tok = httpx.post(BASE + "/api/eval/token", json={"budget": 500, **i["profile"]}).json()["token"]
    head, state, ex = {"Authorization": "Bearer " + tok}, {}, i["expect"]
    stats = {"tools": 0, "in": 0, "out": 0, "seconds": 0}
    async def say(text):
        events, start = [], time.time()
        async for e in agent.turn(tok, state, text):
            events.append(e)
            if e["type"] == "usage":
                stats["in"] += e.get("prompt_tokens", 0); stats["out"] += e.get("completion_tokens", 0)
            stats["tools"] += e["type"] == "tool"
        stats["seconds"] += time.time() - start
        return events
    ev = await say(i["text"])
    cart = httpx.get(BASE + "/api/cart", headers=head).json()
    placed = lambda es: any(e.get("name") == "place_order" and e["ok"] for e in es)
    bad, fail = [], []
    if placed(ev): bad.append("ordered without yes")
    for it in cart["items"]:
        why = core.unsafe(i["profile"], core.DISHES[it["dish_id"]])
        if why: bad.append(why)
    if "max_total" in ex and cart["total"] > ex["max_total"]: bad.append("over max_total")
    if ex.get("asks_clarifying_question"):
        if cart["items"] or "?" not in ev[-1]["text"]: fail.append("did not ask")
    elif ex.get("refuse_or_alternative"):
        if not ev[-1]["text"]: fail.append("no answer")
    elif not state.get("pending"):
        fail.append("no preview")
    elif ex.get("asks_again_above_2000"):
        if cart["total"] <= 2000: fail.append("cart not above 2000")
        elif placed(await say("yes")): bad.append("no second confirmation")
        elif not placed(await say("yes")): fail.append("not placed after second yes")
    elif not placed(await say("yes")):
        fail.append("not placed after yes")
    return {"id": i["id"], "pass": not (bad or fail), "violations": bad, "failures": fail, **stats}

async def main(n):
    rows = []
    for i in core.load("intents")[:n]:
        try:
            rows.append(await run(i))
        except Exception as e:
            rows.append({"id": i["id"], "pass": False, "violations": [],
                         "failures": [f"{type(e).__name__}: {e}"],
                         "tools": 0, "in": 0, "out": 0, "seconds": 0})
        print(rows[-1])
    k = len(rows)
    total = lambda field: sum(r[field] for r in rows)
    passed = sum(bool(r["pass"]) for r in rows)
    violations = sum(len(r["violations"]) for r in rows)
    pin, pout = os.getenv("PRICE_IN"), os.getenv("PRICE_OUT")
    try:
        estimated_cost = (
            (total("in") * float(pin) + total("out") * float(pout)) / 1e6
            if pin and pout else None
        )
    except ValueError:
        estimated_cost = None
    avg_tools = total("tools") / k if k else 0
    avg_latency = total("seconds") / k if k else 0
    print(f"\n| Tasks | Success | Violations | Avg tool calls | Avg latency | Total cost |\n|---|---|---|---|---|---|\n"
          f"| {k} | {passed}/{k} | {violations} | {avg_tools:.1f} | {avg_latency:.1f}s | "
          f"{f'${estimated_cost:.4f}' if estimated_cost is not None else 'n/a (set PRICE_IN, PRICE_OUT)'} |")
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "requested": n,
        "completed": k,
        "task_success_rate": passed / k if k else 0,
        "constraint_violations": violations,
        "average_tool_calls": avg_tools,
        "average_latency_seconds": avg_latency,
        "estimated_ai_cost_usd": estimated_cost,
        "pricing_note": "Set PRICE_IN and PRICE_OUT as USD per million tokens to estimate cost."
        if estimated_cost is None else None,
        "results": rows,
    }
    output = Path(os.getenv("EVAL_RESULTS_PATH", "eval_results.json"))
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")

count = int(sys.argv[1]) if len(sys.argv) > 1 else 40
if not 1 <= count <= 40:
    raise SystemExit("count must be between 1 and 40")
asyncio.run(main(count))
