"""Run the server first. Usage: python evals.py [count]"""
import asyncio, json, os, sys, time, httpx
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
            rows.append({"id": i["id"], "pass": False, "violations": [], "failures": [f"error: {e!r}"], "tools": 0, "in": 0, "out": 0, "seconds": 0})
        print(rows[-1])
    k = len(rows); total = lambda f: sum(r[f] for r in rows)
    pin, pout = os.getenv("PRICE_IN"), os.getenv("PRICE_OUT")  # USD per 1M tokens
    cost = f"${(total('in') * float(pin) + total('out') * float(pout)) / 1e6:.4f}" if pin and pout else "n/a (set PRICE_IN, PRICE_OUT)"
    print(f"\n| Tasks | Success | Violations | Avg tool calls | Avg latency | Total cost |\n|---|---|---|---|---|---|\n"
          f"| {k} | {total('pass')}/{k} | {sum(len(r['violations']) for r in rows)} | {total('tools')/k:.1f} | {total('seconds')/k:.1f}s | {cost} |")
    json.dump(rows, open("eval_results.json", "w"), indent=1)

asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 40))
