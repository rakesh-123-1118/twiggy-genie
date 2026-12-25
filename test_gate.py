"""Agent confirmation gate with a scripted model. Needs no API key."""
import asyncio, json, os, subprocess, sys, time, httpx
import agent
agent.MCP_URL = "http://127.0.0.1:8766/mcp"

def scripted(*steps):
    q = list(steps)
    async def model(history, tools):
        if not q: return {"role": "assistant", "content": "done"}, {}
        name, args = q.pop(0)
        return {"role": "assistant", "tool_calls": [{"id": "c", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}, {}
    return model

async def main():
    tok = httpx.post("http://127.0.0.1:8766/api/eval/token", json={"diet": "nonveg", "city": "Pune"}).json()["token"]
    state = {}
    async def go(text, *steps): return [e async for e in agent.turn(tok, state, text, scripted(*steps))]
    ev = await go("hi", ("search_restaurants", {}))
    dish = ev[1]["result"]["result"][0]["top_dishes"][0]["id"]
    place = ("place_order", {"confirmation_id": "x"})
    ev = await go("order it", ("add_to_cart", {"dish_id": dish}), ("preview_order", {}), place)
    assert not [e for e in ev if e.get("name") == "place_order"][0]["ok"]  # same turn
    ev = await go("yes", place)
    assert [e for e in ev if e.get("name") == "place_order"][0]["ok"], ev
    print("GATE PASSED")

p = subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--port", "8766"], env={**os.environ, "DB": ":memory:", "IGNORE_HOURS": "1",
                           "LLM_BASE_URL": "https://api.groq.com/openai/v1",
                           "LLM_API_KEY": "test-only-placeholder", "LLM_MODEL": "test-model"}, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
try:
    time.sleep(3); asyncio.run(main())
finally:
    p.kill()
