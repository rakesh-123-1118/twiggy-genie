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
    async def go(text, *steps, language="English"):
        return [e async for e in agent.turn(tok, state, text, scripted(*steps), language=language)]
    ev = await go("hi", ("search_restaurants", {}))
    restaurants = ev[1]["result"]["result"]
    selected = None
    for restaurant in restaurants:
        for item in restaurant["top_dishes"]:
            search = await go("find " + item["name"], ("search_menu_items", {
                "query": item["name"], "restaurant_name": restaurant["name"],
            }))
            result = next(e for e in search if e.get("name") == "search_menu_items")["result"]
            result = result.get("result", result)
            if result["total_matches"] == 1 and not result["truncated"]:
                selected = (restaurant, item)
                break
        if selected:
            break
    assert selected, "test data should include a unique exact menu item"
    restaurant, item = selected
    dish = item["id"]
    place = ("place_order", {"confirmation_id": "x"})
    ev = await go(
        "Add " + item["name"] + " to my cart",
        ("search_menu_items", {"query": "Add " + item["name"], "restaurant_name": restaurant["name"]}),
        ("add_cart_item", {"dish_id": dish}),
        ("preview_order", {}),
        place,
        language="Hindi",
    )
    assert [e for e in ev if e.get("name") == "add_cart_item"][0]["ok"], ev
    assert not [e for e in ev if e.get("name") == "place_order"][0]["ok"]  # same turn
    assert "Reply only in Hindi" in state["history"][0]["content"]
    ev = await go("yes", place)
    assert [e for e in ev if e.get("name") == "place_order"][0]["ok"], ev

    ev = await go(
        "Add two " + item["name"],
        ("search_menu_items", {"query": item["name"], "restaurant_name": restaurant["name"]}),
        ("add_cart_item", {"dish_id": dish, "quantity": 2}),
    )
    assert [e for e in ev if e.get("name") == "add_cart_item"][0]["ok"], ev
    ev = await go(
        "Remove " + item["name"] + " from my cart",
        ("view_cart", {}),
        ("add_to_cart", {"dish_id": dish, "quantity": 0}),
    )
    assert [e for e in ev if e.get("name") == "add_to_cart"][0]["ok"], ev
    assert httpx.get("http://127.0.0.1:8766/api/cart",
                     headers={"Authorization": f"Bearer {tok}"}).json()["items"] == []

    ev = await go(
        "Add " + item["name"],
        ("search_menu_items", {"query": item["name"], "restaurant_name": restaurant["name"]}),
        ("add_cart_item", {"dish_id": dish}),
    )
    assert [e for e in ev if e.get("name") == "add_cart_item"][0]["ok"], ev
    ev = await go("Clear my cart", ("clear_cart", {}))
    assert [e for e in ev if e.get("name") == "clear_cart"][0]["ok"], ev

    async def unavailable_model(*_):
        raise agent.LLMError("rate_limited", "provider unavailable in scripted fallback test")

    fallback_state = {}
    fallback = [e async for e in agent.turn(
        tok, fallback_state, "Add two " + item["name"] + " from " + restaurant["name"] + " to my cart.",
        unavailable_model, language="Hindi",
    )]
    assert any(e.get("type") == "notice" for e in fallback)
    fallback_adds = [e for e in fallback if e.get("name") == "add_cart_item"]
    assert fallback_adds and fallback_adds[0]["ok"], fallback
    assert "जोड़" in fallback[-1]["text"]
    current_cart = httpx.get("http://127.0.0.1:8766/api/cart",
                             headers={"Authorization": f"Bearer {tok}"}).json()
    assert current_cart["items"][0]["qty"] == 2
    shown = [e async for e in agent.turn(
        tok, fallback_state, "Show my cart", unavailable_model, language="Hindi",
    )]
    assert "आपका कार्ट" in shown[-1]["text"]
    removed = [e async for e in agent.turn(
        tok, fallback_state, "Remove " + item["name"] + " from my cart",
        unavailable_model, language="Hindi",
    )]
    assert [e for e in removed if e.get("name") == "add_to_cart"][0]["ok"], removed
    assert not [e for e in removed if e.get("name") == "clear_cart"]
    assert httpx.get("http://127.0.0.1:8766/api/cart",
                     headers={"Authorization": f"Bearer {tok}"}).json()["items"] == []
    fallback_add_again = [e async for e in agent.turn(
        tok, fallback_state, "Add " + item["name"] + " from " + restaurant["name"],
        unavailable_model, language="Hindi",
    )]
    assert [e for e in fallback_add_again if e.get("name") == "add_cart_item"][0]["ok"]
    cleared = [e async for e in agent.turn(
        tok, fallback_state, "Clear my cart", unavailable_model, language="Hindi",
    )]
    assert [e for e in cleared if e.get("name") == "clear_cart"][0]["ok"], cleared
    assert httpx.get("http://127.0.0.1:8766/api/cart",
                     headers={"Authorization": f"Bearer {tok}"}).json()["items"] == []

    exact_token = httpx.post("http://127.0.0.1:8766/api/eval/token", json={
        "diet": "veg", "city": "Bengaluru", "budget": 10000,
    }).json()["token"]
    exact_headers = {"Authorization": f"Bearer {exact_token}"}
    exact_state = {}
    exact_prompt = "Choose Chaat Hub 1, Mysore Masala Dosa (Large). Add 2 quantities to my cart"
    exact_flow = [e async for e in agent.turn(
        exact_token, exact_state, exact_prompt, unavailable_model,
    )]
    exact_add = [e for e in exact_flow if e.get("name") == "add_cart_item"]
    assert exact_add and exact_add[0]["ok"], exact_flow
    assert "Added 2 × Mysore Masala Dosa (Large)" in exact_flow[-1]["text"]
    exact_cart = httpx.get("http://127.0.0.1:8766/api/cart", headers=exact_headers).json()
    assert exact_cart["items"] == [{
        "dish_id": "D0025", "name": "Mysore Masala Dosa (Large)",
        "qty": 2, "price": 343,
    }], exact_cart
    assert (exact_cart["total"], exact_cart["delivery_fee"], exact_cart["grand_total"]) == (686, 40, 726)

    ambiguous_token = httpx.post("http://127.0.0.1:8766/api/eval/token", json={
        "diet": "veg", "city": "Hyderabad", "budget": 10000,
    }).json()["token"]
    ambiguous_flow = [e async for e in agent.turn(
        ambiguous_token, {}, "Add Mysore Masala Dosa (Large) to my cart", unavailable_model,
    )]
    assert "multiple exact matches" in ambiguous_flow[-1]["text"], ambiguous_flow
    assert not [e for e in ambiguous_flow if e.get("name") == "add_cart_item"]
    assert httpx.get(
        "http://127.0.0.1:8766/api/cart",
        headers={"Authorization": f"Bearer {ambiguous_token}"},
    ).json()["items"] == []

    quantity_flow = [e async for e in agent.turn(
        exact_token, exact_state, "Make it two", unavailable_model,
    )]
    assert [e for e in quantity_flow if e.get("name") == "add_to_cart"][0]["ok"], quantity_flow
    assert httpx.get("http://127.0.0.1:8766/api/cart", headers=exact_headers).json() == exact_cart

    milder_flow = [e async for e in agent.turn(
        exact_token, exact_state, "Change the dosa to less spicy", unavailable_model,
    )]
    assert "Masala Dosa (Regular)" in milder_flow[-1]["text"], milder_flow[-1]
    assert not [e for e in milder_flow if e.get("name") == "replace_cart_item"]
    selected_variant = [e async for e in agent.turn(
        exact_token, exact_state, "Masala Dosa (Regular)", unavailable_model,
    )]
    assert [e for e in selected_variant if e.get("name") == "replace_cart_item"][0]["ok"], selected_variant
    replaced_cart = httpx.get(
        "http://127.0.0.1:8766/api/cart", headers=exact_headers,
    ).json()
    assert replaced_cart["items"] == [{
        "dish_id": "D0008", "name": "Masala Dosa (Regular)",
        "qty": 2, "price": 286,
    }], replaced_cart
    assert (replaced_cart["total"], replaced_cart["delivery_fee"], replaced_cart["grand_total"]) == (572, 40, 612)

    httpx.delete("http://127.0.0.1:8766/api/cart", headers=exact_headers).raise_for_status()
    selection_state = {}
    choose_restaurant = [e async for e in agent.turn(
        exact_token, selection_state, "Choose Chaat Hub 1", unavailable_model,
    )]
    assert "Selected Chaat Hub 1" in choose_restaurant[-1]["text"], choose_restaurant
    choose_dish = [e async for e in agent.turn(
        exact_token, selection_state, "Mysore Masala Dosa (Large)", unavailable_model,
    )]
    assert "Selected Mysore Masala Dosa (Large)" in choose_dish[-1]["text"], choose_dish
    followup_add = [e async for e in agent.turn(
        exact_token, selection_state, "Add 2 quantities to my cart", unavailable_model,
    )]
    assert [e for e in followup_add if e.get("name") == "add_cart_item"][0]["ok"], followup_add
    followup_cart = httpx.get(
        "http://127.0.0.1:8766/api/cart", headers=exact_headers,
    ).json()
    assert followup_cart["items"][0]["dish_id"] == "D0025"
    assert followup_cart["items"][0]["qty"] == 2 and followup_cart["grand_total"] == 726

    guarded = {}
    cart_before_guard = httpx.get(
        "http://127.0.0.1:8766/api/cart",
        headers={"Authorization": f"Bearer {tok}"},
    ).json()["items"]
    denied = [e async for e in agent.turn(tok, guarded, "Add this dish", scripted(
        ("add_cart_item", {"dish_id": dish}),
    ))]
    assert [e for e in denied if e.get("name") == "add_cart_item"][0]["ok"] is False
    assert httpx.get("http://127.0.0.1:8766/api/cart",
                     headers={"Authorization": f"Bearer {tok}"}).json()["items"] == cart_before_guard
    print("GATE PASSED")

p = subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--port", "8766"], env={**os.environ, "DB": ":memory:", "IGNORE_HOURS": "1",
                           "EVAL_TOKEN_ENABLED": "true",
                           "LLM_BASE_URL": "https://api.groq.com/openai/v1",
                           "LLM_API_KEY": "test-only-placeholder", "LLM_MODEL": "test-model"}, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
try:
    time.sleep(3); asyncio.run(main())
finally:
    p.kill()
