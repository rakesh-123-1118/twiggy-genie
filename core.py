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

def auth(token):
    u = db.execute("SELECT * FROM users WHERE token=?", (H(token),)).fetchone()
    need(u, "invalid bearer token")
    return u["id"], json.loads(u["profile"]), json.loads(u["cart"])

def is_open(r):
    now = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%H:%M")
    a, b = r["open_hours"].split("-")
    inside = a <= now < b if a < b else now >= a or now < b
    return r["is_open"] and (inside or os.getenv("IGNORE_HOURS") == "1")

def eta(p, r, prep):
    lat, lng = (p.get("lat"), p.get("lng"))
    if lat is None or lng is None: lat, lng = CITIES[p["city"]]
    x = math.radians(r["lng"] - lng) * math.cos(math.radians(lat))
    km = 6371 * math.hypot(x, math.radians(r["lat"] - lat))
    return round(prep + km / 20 * 60)  # assumes 20 km/h

def unsafe(p, d):
    bad = {norm(a) for a in d["allergens"]} & {norm(a) for a in p.get("allergens", [])}
    if bad: return "contains your allergen: " + ", ".join(sorted(bad))
    if d["veg_type"] not in DIETS[p["diet"]] or (p["diet"] == "jain" and not d["jain_friendly"]):
        return f"breaks your {p['diet']} diet"

def menu(p, rid, max_price=None, max_eta=None, veg_only=False, min_spice=None, max_spice=None):
    r = RESTS.get(rid); need(r and r["city"] == p["city"], "restaurant not found in your city")
    return [{**d, "eta_minutes": eta(p, r, d["prep_minutes"])} for d in DISHES.values()
            if d["restaurant_id"] == rid and not unsafe(p, d)
            and (max_price is None or d["price"] <= max_price)
            and (max_eta is None or eta(p, r, d["prep_minutes"]) <= max_eta)
            and (not veg_only or d["veg_type"] == "veg")
            and (min_spice is None or d["spice_level"] >= min_spice)
            and (max_spice is None or d["spice_level"] <= max_spice)]

def search(p, cuisine=None, min_rating=0, limit=10, **f):
    out = []
    for r in RESTS.values():
        if r["city"] != p["city"] or not is_open(r) or r["rating"] < min_rating: continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower(): continue
        m = menu(p, r["id"], **f)
        if m:
            top = sorted(m, key=lambda d: -d["rating"])[:3]
            out.append({**r, "matching_dishes": len(m), "top_dishes": top})
    return sorted(out, key=lambda r: -r["rating"])[:limit]

def view(uid):
    _, p, cart = (uid, *[json.loads(x) for x in db.execute("SELECT profile,cart FROM users WHERE id=?", (uid,)).fetchone()])
    items = [{"dish_id": i, "name": DISHES[i]["name"], "qty": q, "price": DISHES[i]["price"]} for i, q in cart.items()]
    total = sum(i["price"] * i["qty"] for i in items)
    out = {"items": items, "total": total, "warnings": []}
    if cart:
        rid = DISHES[next(iter(cart))]["restaurant_id"]
        out.update(restaurant_id=rid, restaurant=RESTS[rid]["name"],
                   eta_minutes=eta(p, RESTS[rid], max(DISHES[i]["prep_minutes"] for i in cart)))
    if p.get("budget") and total > p["budget"]: out["warnings"].append(f"over your budget of ₹{p['budget']}")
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
    if c["total"] > HIGH and not (row["asked"] and confirm_high_value):
        db.execute("UPDATE confirms SET asked=1 WHERE id=?", (cid,))
        raise Refused(f"Total ₹{c['total']} is above ₹{HIGH}. Ask the user again; only after a new yes, retry with confirm_high_value=true")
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
