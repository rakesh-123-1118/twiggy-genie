import os, asyncio, subprocess, sys, time, httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
env = {**os.environ, "DB": ":memory:", "IGNORE_HOURS": "1",
       "LLM_BASE_URL": "https://api.groq.com/openai/v1",
       "LLM_API_KEY": "test-only-placeholder", "LLM_MODEL": "test-model"}
U = "http://127.0.0.1:8765"

async def main():
    tok = httpx.post(U + "/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}).json()["token"]
    async with streamablehttp_client(U + "/mcp", headers={"Authorization": f"Bearer {tok}"}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            assert len((await s.list_tools()).tools) == 8
            found = (await s.call_tool("search_restaurants", {"max_price": 300})).structuredContent["result"]
            dish = found[0]["top_dishes"][0]["id"]
            assert not (await s.call_tool("add_to_cart", {"dish_id": dish})).isError
            assert (await s.call_tool("place_order", {"confirmation_id": "fake"})).isError
            cid = (await s.call_tool("preview_order", {})).structuredContent["confirmation_id"]
            await s.call_tool("add_to_cart", {"dish_id": dish, "quantity": 2})
            assert (await s.call_tool("place_order", {"confirmation_id": cid})).isError  # stale
            cid = (await s.call_tool("preview_order", {})).structuredContent["confirmation_id"]
            o = await s.call_tool("place_order", {"confirmation_id": cid})
            assert o.structuredContent["status"] == "PLACED", o
            assert (await s.call_tool("place_order", {"confirmation_id": cid})).isError  # reuse
    print("ALL PASSED")

p = subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--port", "8765"], env=env, stderr=subprocess.DEVNULL)
try:
    time.sleep(3); asyncio.run(main())
finally:
    p.kill()
