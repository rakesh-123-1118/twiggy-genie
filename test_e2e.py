import os, asyncio, subprocess, sys, time, httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
env = {**os.environ, "DB": ":memory:", "IGNORE_HOURS": "1",
       "EVAL_TOKEN_ENABLED": "true",
       "LLM_BASE_URL": "https://api.groq.com/openai/v1",
       "LLM_API_KEY": "test-only-placeholder", "LLM_MODEL": "test-model"}
U = "http://127.0.0.1:8765"

async def main():
    tok = httpx.post(U + "/api/eval/token", json={
        "diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 100000,
    }).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}
    assert httpx.get(U + "/healthz").json() == {"status": "ok"}
    async with streamablehttp_client(U + "/mcp", headers={"Authorization": f"Bearer {tok}"}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            assert len((await s.list_tools()).tools) == 13
            found = (await s.call_tool("search_restaurants", {"max_price": 300})).structuredContent["result"]
            menu_result = await s.call_tool("get_menu", {"restaurant_id": found[0]["id"]})
            assert not menu_result.isError
            assert menu_result.structuredContent["result"][0]["food_category"]
            dish = found[0]["top_dishes"][0]["id"]
            dish_name = found[0]["top_dishes"][0]["name"]
            menu_search = await s.call_tool("search_menu_items", {
                "query": f"Add 2 {dish_name} to my cart",
                "restaurant_name": found[0]["name"],
            })
            assert not menu_search.isError
            search_data = menu_search.structuredContent
            if "result" in search_data:
                search_data = search_data["result"]
            assert any(item["dish_id"] == dish and item["match_type"] == "exact"
                       for item in search_data["matches"])
            matching_restaurants = httpx.get(U + "/api/restaurants", headers=headers,
                                              params={"q": found[0]["name"]}).json()
            assert any(r["id"] == found[0]["id"] for r in matching_restaurants)
            matching_dishes = httpx.get(U + "/api/restaurants", headers=headers,
                                        params={"q": found[0]["top_dishes"][0]["name"]}).json()
            assert any(dish["name"] == found[0]["top_dishes"][0]["name"]
                       for r in matching_dishes for dish in r["top_dishes"])
            categorized = httpx.get(U + "/api/restaurants", headers=headers,
                                    params={"category": found[0]["top_dishes"][0]["food_category"]}).json()
            assert categorized
            jain_results = httpx.get(U + "/api/restaurants", headers=headers,
                                     params={"jain_only": "true"}).json()
            assert all(dish["jain_friendly"] for restaurant in jain_results
                       for dish in restaurant["top_dishes"])
            spice_results = httpx.get(U + "/api/restaurants", headers=headers,
                                      params={"min_spice": 2, "max_spice": 2}).json()
            assert all(dish["spice_level"] == 2 for restaurant in spice_results
                       for dish in restaurant["top_dishes"])
            nearest = httpx.get(U + "/api/restaurants", headers=headers,
                                params={"sort_by": "distance"}).json()
            assert nearest and nearest[0]["distance_km"] <= nearest[-1]["distance_km"]
            assert all("eta_minutes" in restaurant for restaurant in nearest)
            detail = httpx.get(U + "/api/restaurants/" + found[0]["id"], headers=headers).json()
            assert detail["name"] == found[0]["name"] and detail["menu_item_count"] > 0
            assert httpx.get(U + "/api/restaurants", params={"q": "x" * 101},
                             headers=headers).status_code == 422
            assert httpx.get(U + "/api/restaurants").status_code == 401
            first_add = await s.call_tool("add_to_cart", {"dish_id": dish})
            assert not first_add.isError
            cart_data = first_add.structuredContent
            assert cart_data["items"][0]["qty"] == 1
            assert cart_data["grand_total"] == cart_data["total"] + cart_data["delivery_fee"]
            incremented = await s.call_tool("add_cart_item", {"dish_id": dish, "quantity": 1})
            assert not incremented.isError
            assert incremented.structuredContent["items"][0]["qty"] == 2
            other_restaurants = (await s.call_tool("search_restaurants", {})).structuredContent["result"]
            other_restaurant = next(r for r in other_restaurants if r["id"] != found[0]["id"])
            other_menu = (await s.call_tool(
                "get_menu", {"restaurant_id": other_restaurant["id"]}
            )).structuredContent["result"]
            rejected_replace = await s.call_tool("replace_cart_item", {
                "old_dish_id": dish, "new_dish_id": other_menu[0]["id"],
            })
            assert rejected_replace.isError
            assert httpx.get(U + "/api/cart", headers=headers).json()["items"][0]["dish_id"] == dish
            same_restaurant_menu = menu_result.structuredContent["result"]
            alternative = next(item for item in same_restaurant_menu if item["id"] != dish)
            replaced = await s.call_tool("replace_cart_item", {
                "old_dish_id": dish, "new_dish_id": alternative["id"],
            })
            assert not replaced.isError
            assert replaced.structuredContent["items"] == [{
                "dish_id": alternative["id"], "name": alternative["name"],
                "qty": 2, "price": alternative["price"],
            }]
            dish = alternative["id"]
            other_token = httpx.post(U + "/api/eval/token", json={
                "diet": "veg", "city": "Bengaluru",
            }).json()["token"]
            other_headers = {"Authorization": f"Bearer {other_token}"}
            assert httpx.get(U + "/api/cart", headers=other_headers).json()["items"] == []
            assert (await s.call_tool("place_order", {"confirmation_id": "fake"})).isError
            cid = (await s.call_tool("preview_order", {})).structuredContent["confirmation_id"]
            await s.call_tool("add_to_cart", {"dish_id": dish, "quantity": 3})
            assert (await s.call_tool("place_order", {"confirmation_id": cid})).isError  # stale
            cid = (await s.call_tool("preview_order", {})).structuredContent["confirmation_id"]
            o = await s.call_tool("place_order", {"confirmation_id": cid})
            assert o.structuredContent["status"] == "PLACED", o
            history = httpx.get(U + "/api/orders", headers=headers).json()
            assert any(item["order_id"] == o.structuredContent["order_id"] for item in history)
            listed_orders = await s.call_tool("list_orders", {})
            listed_orders_data = listed_orders.structuredContent
            if "result" in listed_orders_data:
                listed_orders_data = listed_orders_data["result"]
            assert any(item["order_id"] == o.structuredContent["order_id"]
                       for item in listed_orders_data)
            assert (await s.call_tool("place_order", {"confirmation_id": cid})).isError  # reuse
            assert httpx.get(U + "/api/orders", headers=other_headers).json() == []
            assert httpx.get(U + "/api/orders/" + o.structuredContent["order_id"],
                             headers=other_headers).status_code != 200
            assert httpx.get(U + "/api/profile", headers=headers).status_code == 200
            assert httpx.get(U + "/api/profile", headers=other_headers).json()["city"] == "Bengaluru"
            budget_token = httpx.post(U + "/api/eval/token", json={
                "diet": "veg", "city": "Bengaluru", "budget": 1,
            }).json()["token"]
            budget_headers = {"Authorization": f"Bearer {budget_token}"}
            budget_add = httpx.post(U + "/api/cart/add", headers=budget_headers,
                                    json={"dish_id": dish, "quantity": 50})
            assert budget_add.status_code == 200
            budget_preview = httpx.post(U + "/api/orders/preview", headers=budget_headers).json()
            assert any("budget" in item for item in budget_preview["warnings"])
            refused = httpx.post(U + "/api/orders", headers=budget_headers, json={
                "confirmation_id": budget_preview["confirmation_id"],
            })
            assert refused.status_code == 400
            assert "budget" in refused.json()["error"]
            if budget_preview["total"] > 2000:
                assert "above ₹2000" in refused.json()["error"]
            confirmed = httpx.post(U + "/api/orders", headers=budget_headers, json={
                "confirmation_id": budget_preview["confirmation_id"],
                "confirm_high_value": True,
            })
            assert confirmed.status_code == 200
            cancelled = httpx.post(U + "/api/orders/" + confirmed.json()["order_id"] + "/cancel",
                                   headers=budget_headers)
            assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
            await s.call_tool("add_to_cart", {"dish_id": dish})
            cleared = await s.call_tool("clear_cart", {})
            assert not cleared.isError and cleared.structuredContent["items"] == []
            assert cleared.structuredContent["grand_total"] == 0
            rest_added = httpx.post(U + "/api/cart/add", headers=headers,
                                    json={"dish_id": dish, "quantity": 2})
            assert rest_added.status_code == 200 and rest_added.json()["items"][0]["qty"] == 2
            rest_cleared = httpx.delete(U + "/api/cart", headers=headers)
            assert rest_cleared.status_code == 200 and rest_cleared.json()["items"] == []
    print("ALL PASSED")

p = subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--port", "8765"], env=env, stderr=subprocess.DEVNULL)
try:
    time.sleep(3); asyncio.run(main())
finally:
    p.kill()
