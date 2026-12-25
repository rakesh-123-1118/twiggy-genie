import json, math, os, re, sqlite3, hashlib, hmac, secrets, time
from datetime import datetime, timezone, timedelta

load = lambda n: json.load(open(os.path.join(os.path.dirname(__file__), "data", n + ".json"), encoding="utf-8"))
# Descriptions are untrusted (prompt injections) and no client needs them: drop at load.
RESTS = {r["id"]: {k: v for k, v in r.items() if k != "description"} for r in load("restaurants")}
DISHES = {d["id"]: d for d in load("dishes")}
CITIES = {c: tuple(sum(r[k] for r in RESTS.values() if r["city"] == c) /
                   sum(r["city"] == c for r in RESTS.values()) for k in ("lat", "lng"))
          for c in {r["city"] for r in RESTS.values()}}
DIETS = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}
FLOW = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
STEP, TTL, HIGH = int(os.getenv("STEP_SECONDS", 30)), 300, 2000

db = sqlite3.connect(os.getenv("DB", "genie.db"), check_same_thread=False, isolation_level=None)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, pw TEXT, token TEXT UNIQUE, profile TEXT, cart TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS confirms(id TEXT PRIMARY KEY, user INT, snap TEXT, expires REAL, used INT DEFAULT 0, asked INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user INT, data TEXT, created REAL, cancelled INT DEFAULT 0);
""")

class Refused(ValueError): pass

def need(ok, msg):
    if not ok: raise Refused(msg)

def norm(a):
    a = a.strip().lower()
    return a[:-1] if a.endswith("s") else a

H = lambda s: hashlib.sha256(s.encode()).hexdigest()
def kdf(pw, salt): return hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

def create_user(profile, email=None, password=None):
    need(profile.get("diet") in DIETS, "diet must be one of " + ", ".join(DIETS))
    need(profile.get("city") in CITIES, "city must be one of " + ", ".join(sorted(CITIES)))
    need(0 <= profile.get("budget", 500) <= 100000, "budget must be between 0 and 100000")
    need((profile.get("lat") is None) == (profile.get("lng") is None), "latitude and longitude must be provided together")
    if profile.get("lat") is not None:
        need(-90 <= profile["lat"] <= 90 and -180 <= profile["lng"] <= 180, "invalid latitude or longitude")
    pw = None
    if password:
        salt = secrets.token_hex(16); pw = salt + ":" + kdf(password, salt)
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO users(email,pw,token,profile) VALUES(?,?,?,?)", (email, pw, H(token), json.dumps(profile)))
    return token

def login(email, password):
    u = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    need(u and hmac.compare_digest(u["pw"].split(":")[1], kdf(password, u["pw"].split(":")[0])), "bad email or password")
    token = secrets.token_urlsafe(32)
    db.execute("UPDATE users SET token=? WHERE id=?", (H(token), u["id"]))
    return token

def logout(token):
    uid = auth(token)[0]
    db.execute("UPDATE users SET token=NULL WHERE id=? AND token=?", (uid, H(token)))
    return {"logged_out": True}

def update_profile(token, profile):
    uid, current, cart = auth(token)
    updated = {**current, **profile}
    need(updated.get("diet") in DIETS, "diet must be one of " + ", ".join(DIETS))
    need(updated.get("city") in CITIES, "city must be one of " + ", ".join(sorted(CITIES)))
    need(0 <= updated.get("budget", 500) <= 100000, "budget must be between 0 and 100000")
    need(len(updated.get("address", "")) <= 250, "address must be at most 250 characters")
    need((updated.get("lat") is None) == (updated.get("lng") is None), "latitude and longitude must be provided together")
    if updated.get("lat") is not None:
        need(-90 <= updated["lat"] <= 90 and -180 <= updated["lng"] <= 180, "invalid latitude or longitude")
    allergens = updated.get("allergens", [])
    need(isinstance(allergens, list) and len(allergens) <= 30, "allergens must be a list of at most 30 items")
    updated["allergens"] = sorted({str(item).strip().lower() for item in allergens if str(item).strip()})
    for dish_id in cart:
        dish = DISHES[dish_id]
        restaurant = RESTS[dish["restaurant_id"]]
        need(restaurant["city"] == updated["city"] and not unsafe(updated, dish),
             "profile changes conflict with your cart; update or clear the cart first")
    db.execute("UPDATE users SET profile=? WHERE id=?", (json.dumps(updated), uid))
    return updated

def auth(token):
    u = db.execute("SELECT * FROM users WHERE token=?", (H(token),)).fetchone()
    need(u, "invalid bearer token")
    return u["id"], json.loads(u["profile"]), json.loads(u["cart"])

def is_open(r):
    now = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%H:%M")
    a, b = r["open_hours"].split("-")
    inside = a <= now < b if a < b else now >= a or now < b
    return r["is_open"] and (inside or os.getenv("IGNORE_HOURS") == "1")

def distance_km(p, r):
    lat, lng = (p.get("lat"), p.get("lng"))
    if lat is None or lng is None: lat, lng = CITIES[p["city"]]
    x = math.radians(r["lng"] - lng) * math.cos(math.radians(lat))
    return 6371 * math.hypot(x, math.radians(r["lat"] - lat))


def eta(p, r, prep):
    return round(prep + distance_km(p, r) / 20 * 60)  # assumes 20 km/h

def unsafe(p, d):
    bad = {norm(a) for a in d["allergens"]} & {norm(a) for a in p.get("allergens", [])}
    if bad: return "contains your allergen: " + ", ".join(sorted(bad))
    if d["veg_type"] not in DIETS[p["diet"]] or (p["diet"] == "jain" and not d["jain_friendly"]):
        return f"breaks your {p['diet']} diet"


def food_category(d):
    name = d["name"].lower()
    if any(term in name for term in ("brownie", "custard", "gulab", "rasmalai", "chikki")):
        return "Desserts"
    if any(term in name for term in ("dosa", "idli", "vada", "upma", "lemon rice")):
        return "South Indian"
    if any(term in name for term in ("salad", "sprouts", "millet khichdi", "grilled chicken bowl")):
        return "Healthy"
    if any(term in name for term in ("chaat", "puri", "pav bhaji", "dabeli", "kathi roll", "paratha")):
        return "Snacks"
    return "Main Course"


def menu(p, rid, max_price=None, max_eta=None, veg_only=False, nonveg_only=False, egg_only=False,
         jain_only=False, min_spice=None, max_spice=None):
    r = RESTS.get(rid); need(r and r["city"] == p["city"], "restaurant not found in your city")
    return [{**d, "food_category": food_category(d), "eta_minutes": eta(p, r, d["prep_minutes"])} for d in DISHES.values()
            if d["restaurant_id"] == rid and not unsafe(p, d)
            and (max_price is None or d["price"] <= max_price)
            and (max_eta is None or eta(p, r, d["prep_minutes"]) <= max_eta)
            and (not veg_only or d["veg_type"] == "veg")
            and (not nonveg_only or d["veg_type"] == "nonveg")
            and (not egg_only or d["veg_type"] == "egg")
            and (not jain_only or d["jain_friendly"])
            and (min_spice is None or d["spice_level"] >= min_spice)
            and (max_spice is None or d["spice_level"] <= max_spice)]


def restaurant_detail(p, rid):
    r = RESTS.get(rid)
    need(r is not None and r["city"] == p["city"], "restaurant not found in your city")
    safe_menu = menu(p, rid)
    return {
        **r,
        "open_now": is_open(r),
        "menu_item_count": len(safe_menu),
        "distance_km": round(distance_km(p, r), 1),
        "eta_minutes": eta(p, r, min((dish["prep_minutes"] for dish in safe_menu), default=30)),
    }


def search(p, cuisine=None, min_rating=0, limit=10, q=None, category=None, sort_by="rating", **f):
    query = (q or "").strip().casefold()
    category = (category or "").strip().casefold()
    out = []
    for r in RESTS.values():
        if r["city"] != p["city"] or not is_open(r) or r["rating"] < min_rating: continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower(): continue
        dishes = menu(p, r["id"], **f)
        name_match = bool(query and query in r["name"].casefold())
        matches = [d for d in dishes
                   if (not query or name_match or query in d["name"].casefold())
                   and (not category or category == d["food_category"].casefold())]
        if category and not matches:
            continue
        if not matches and not name_match:
            continue
        top = sorted(matches, key=lambda d: -d["rating"])[:3]
        minimum_prep = min((dish["prep_minutes"] for dish in matches), default=30)
        out.append({
            **r,
            "open_now": is_open(r),
            "matching_dishes": len(matches),
            "distance_km": round(distance_km(p, r), 1),
            "eta_minutes": eta(p, r, minimum_prep),
            "top_dishes": top,
        })
    if sort_by == "distance":
        out.sort(key=lambda restaurant: (restaurant["distance_km"], -restaurant["rating"]))
    elif sort_by == "eta":
        out.sort(key=lambda restaurant: (restaurant["eta_minutes"], -restaurant["rating"]))
    else:
        out.sort(key=lambda restaurant: -restaurant["rating"])
    return out[:limit]


def search_menu_items(p, query, restaurant_name=None, limit=50):
    stop_words = {"a", "an", "the", "please", "add", "put", "to", "my", "cart", "food", "dish", "item",
                  "one", "some", "want", "give", "me", "order", "two", "three", "four"}
    tokens = [norm(word) for word in re.findall(r"[a-z0-9]+", query.casefold())
              if word not in stop_words and not word.isdigit()]
    normalized_query = " ".join(tokens)
    if not tokens:
        return {"query": query, "matches": [], "total_matches": 0, "truncated": False}

    available_restaurants = [
        r for r in RESTS.values()
        if r["city"] == p["city"] and is_open(r)
    ]
    if restaurant_name:
        exact_restaurants = [
            r for r in available_restaurants
            if r["name"].casefold() == restaurant_name.casefold()
        ]
        available_restaurants = exact_restaurants or [
            r for r in available_restaurants
            if restaurant_name.casefold() in r["name"].casefold()
        ]

    exact, partial = [], []
    for r in available_restaurants:
        for dish in menu(p, r["id"]):
            name_tokens = [norm(word) for word in re.findall(r"[a-z0-9]+", dish["name"].casefold())]
            token_set = set(name_tokens)
            overlap = sum(word in token_set for word in tokens)
            if normalized_query in " ".join(name_tokens) or overlap == len(tokens):
                match_type = "exact"
                exact.append((r, dish, match_type))
            elif overlap:
                partial.append((r, dish, "partial"))

    matches = exact or partial
    matches.sort(key=lambda result: (
        result[0]["name"].casefold(),
        result[1]["name"].casefold(),
        result[1]["price"],
        result[1]["id"],
    ))
    items = [{
        "dish_id": dish["id"],
        "name": dish["name"],
        "food_category": dish["food_category"],
        "veg_type": dish["veg_type"],
        "price": dish["price"],
        "rating": dish["rating"],
        "eta_minutes": dish["eta_minutes"],
        "restaurant_id": restaurant["id"],
        "restaurant": restaurant["name"],
        "cuisine": restaurant["cuisine"],
        "match_type": match_type,
    } for restaurant, dish, match_type in matches[:limit]]
    return {
        "query": query,
        "matches": items,
        "total_matches": len(matches),
        "truncated": len(matches) > limit,
    }


def view(uid):
    _, p, cart = (uid, *[json.loads(x) for x in db.execute("SELECT profile,cart FROM users WHERE id=?", (uid,)).fetchone()])
    items = [{"dish_id": i, "name": DISHES[i]["name"], "qty": q, "price": DISHES[i]["price"]} for i, q in cart.items()]
    total = sum(i["price"] * i["qty"] for i in items)
    delivery_fee = 40 if cart else 0
    out = {"items": items, "total": total, "delivery_fee": delivery_fee,
           "grand_total": total + delivery_fee, "warnings": []}
    if cart:
        rid = DISHES[next(iter(cart))]["restaurant_id"]
        out.update(restaurant_id=rid, restaurant=RESTS[rid]["name"],
                   eta_minutes=eta(p, RESTS[rid], max(DISHES[i]["prep_minutes"] for i in cart)))
    if p.get("budget") is not None and total > p["budget"]:
        out["warnings"].append(f"over your budget of ₹{p['budget']}")
    if total > HIGH: out["warnings"].append(f"above ₹{HIGH}: needs a second confirmation")
    return out

def add(token, dish_id, qty):
    """qty sets the quantity; 0 removes the dish."""
    uid, p, cart = auth(token)
    need(0 <= qty <= 50, "quantity must be 0 to 50")
    if qty == 0: cart.pop(dish_id, None)
    else:
        d = DISHES.get(dish_id); need(d, "unknown dish")
        r = RESTS[d["restaurant_id"]]
        need(r["city"] == p["city"], "restaurant does not deliver to your city")
        need(is_open(r), "restaurant is closed")
        need(not unsafe(p, d), unsafe(p, d))
        need(all(DISHES[i]["restaurant_id"] == r["id"] for i in cart), "cart holds another restaurant; remove those items first")
        cart[dish_id] = qty
    db.execute("UPDATE users SET cart=? WHERE id=?", (json.dumps(cart), uid))
    return view(uid)


def add_item(token, dish_id, quantity=1):
    uid, _, cart = auth(token)
    need(1 <= quantity <= 50, "quantity must be 1 to 50")
    new_quantity = cart.get(dish_id, 0) + quantity
    need(new_quantity <= 50, "quantity cannot exceed 50")
    return add(token, dish_id, new_quantity)

def replace_item(token, old_dish_id, new_dish_id):
    uid, profile, cart = auth(token)
    need(old_dish_id in cart, "item to replace is not in the cart")
    old_dish = DISHES.get(old_dish_id)
    new_dish = DISHES.get(new_dish_id)
    need(old_dish is not None and new_dish is not None, "unknown dish")
    need(old_dish["restaurant_id"] == new_dish["restaurant_id"],
         "replacement must be from the same restaurant")
    restaurant = RESTS[new_dish["restaurant_id"]]
    need(restaurant["city"] == profile["city"], "restaurant does not deliver to your city")
    need(is_open(restaurant), "restaurant is closed")
    need(not unsafe(profile, new_dish), unsafe(profile, new_dish))

    quantity = cart.pop(old_dish_id)
    new_quantity = cart.get(new_dish_id, 0) + quantity
    need(new_quantity <= 50, "quantity cannot exceed 50")
    cart[new_dish_id] = new_quantity
    db.execute("UPDATE users SET cart=? WHERE id=?", (json.dumps(cart), uid))
    return view(uid)


def clear_cart(token):
    uid = auth(token)[0]
    db.execute("UPDATE users SET cart='{}' WHERE id=?", (uid,))
    return view(uid)


def check(uid, p):
    c = view(uid); need(c["items"], "cart is empty")
    need(is_open(RESTS[c["restaurant_id"]]), "restaurant is closed")
    for i in c["items"]: need(not unsafe(p, DISHES[i["dish_id"]]), "cart has an unsafe dish")
    return c

def preview(token):
    uid, p, _ = auth(token); c = check(uid, p); cid = secrets.token_urlsafe(12)
    db.execute("INSERT INTO confirms(id,user,snap,expires) VALUES(?,?,?,?)", (cid, uid, json.dumps(c), time.time() + TTL))
    return {**c, "confirmation_id": cid, "expires_in_seconds": TTL}

def place(token, cid, confirm_high_value=False):
    uid, p, _ = auth(token)
    row = db.execute("SELECT * FROM confirms WHERE id=? AND user=?", (cid, uid)).fetchone()
    need(row and not row["used"] and row["expires"] > time.time(), "invalid or expired confirmation id; call preview_order")
    c = check(uid, p)
    need(json.loads(row["snap"]) == c, "cart changed since preview; call preview_order again")
    over_budget = p.get("budget") is not None and c["total"] > p["budget"]
    above_high_value = c["total"] > HIGH
    if (over_budget or above_high_value) and not (row["asked"] and confirm_high_value):
        if not row["asked"]:
            db.execute("UPDATE confirms SET asked=1 WHERE id=?", (cid,))
        reasons = []
        if over_budget:
            reasons.append(f"above your budget of ₹{p['budget']}")
        if above_high_value:
            reasons.append(f"above ₹{HIGH}")
        raise Refused(
            f"Total ₹{c['total']} is {' and '.join(reasons)}. Ask the user again; "
            "only after a new yes, retry with confirm_high_value=true"
        )
    need(db.execute("UPDATE confirms SET used=1 WHERE id=? AND used=0", (cid,)).rowcount, "confirmation id already used")
    oid = "O" + secrets.token_hex(6)
    db.execute("INSERT INTO orders(id,user,data,created) VALUES(?,?,?,?)", (oid, uid, json.dumps(c), time.time()))
    db.execute("UPDATE users SET cart='{}' WHERE id=?", (uid,))
    return track(token, oid)

def track(token, order_id):
    uid = auth(token)[0]
    o = db.execute("SELECT * FROM orders WHERE id=? AND user=?", (order_id, uid)).fetchone()
    need(o, "order not found")
    status = "CANCELLED" if o["cancelled"] else FLOW[min(int((time.time() - o["created"]) // STEP), 4)]
    return {"order_id": order_id, "status": status, **json.loads(o["data"])}

def cancel(token, order_id):
    need(track(token, order_id)["status"] in FLOW[:2], "too late to cancel")
    db.execute("UPDATE orders SET cancelled=1 WHERE id=?", (order_id,))
    return track(token, order_id)

def order_history(token):
    uid = auth(token)[0]
    rows = db.execute("SELECT id FROM orders WHERE user=? ORDER BY created DESC", (uid,)).fetchall()
    return [track(token, row["id"]) for row in rows]

A = r"(?:peanut|tree[ _-]?nut|nut|dairy|milk|lactose|gluten|soya?|egg|shellfish)s?"
SAID = re.compile(rf"\b(?:no|without|allergic to)\s+({A}(?:(?:\s*,\s*|\s+and\s+|\s+or\s+){A})*)\b|\b({A})[ -](?:free|allergy)", re.I)

def learn_allergies(token, text):
    """Allergies said in chat are saved to the profile, so every later check enforces them."""
    uid, p, _ = auth(token)
    found = set()
    for m in SAID.finditer(text):
        for w in re.findall(A, m.group(1) or m.group(2), re.I):
            w = norm(w)
            if w == "nut": found |= {"peanut", "tree_nut"}
            else: found.add({"milk": "dairy", "lactose": "dairy", "soya": "soy"}.get(w, "tree_nut" if w.startswith("tree") else w))
    if found - set(p.get("allergens", [])):
        p["allergens"] = sorted(found | set(p.get("allergens", [])))
        db.execute("UPDATE users SET profile=? WHERE id=?", (json.dumps(p), uid))
    return found
