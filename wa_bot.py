import os, json, time, threading, hmac, hashlib
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import requests
from groq import Groq

# ---------- SETTINGS (from environment variables) ----------
GROQ_API_KEY = os.environ["GROQ_API_KEY"]
WA_TOKEN = os.environ["WHATSAPP_TOKEN"]                  # system user access token
WA_PHONE_ID = os.environ["WHATSAPP_PHONE_NUMBER_ID"]     # phone number ID (not the phone number)
VERIFY_TOKEN = os.environ["WHATSAPP_VERIFY_TOKEN"]       # a string you invent
APP_SECRET = os.environ["WHATSAPP_APP_SECRET"]           # Meta app secret
WA_API_VERSION = os.environ.get("WHATSAPP_API_VERSION", "v23.0")
OWNER_ID = os.environ.get("OWNER_CHAT_ID", "")           # owner's WhatsApp ID (use /whoami)
MODEL = os.environ.get("MODEL", "openai/gpt-oss-120b")
DATA_DIR = os.environ.get("DATA_DIR", "data_wa")
KEY_PREFIX = os.environ.get("KEY_PREFIX", "wa_")         # keeps WhatsApp data apart from Telegram data
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")
os.makedirs(DATA_DIR, exist_ok=True)

MEMORY_FILE = f"{DATA_DIR}/customers.json"
ORDERS_FILE = f"{DATA_DIR}/orders.json"
ALERTS_FILE = f"{DATA_DIR}/owner_alerts.json"
client = Groq(api_key=GROQ_API_KEY)

# ===== CHANGE THIS PART FOR EACH CLIENT =====
BUSINESS = {
    "name": "Vicky's Kitchen",
    "location": "Lagos",
    "hours": "Monday to Saturday, 10am to 8pm",
    "delivery_fee": 1000,
    "delivery_info": "We deliver within Lagos Island and Mainland. Delivery takes 45 to 60 minutes.",
    "payment": "Pay by bank transfer before delivery. The owner will send account details after you confirm your order.",
}
CATALOG = {
    "jollof rice": {"price": 2500, "unit": "plate"},
    "fried rice": {"price": 2500, "unit": "plate"},
    "grilled chicken": {"price": 1500, "unit": "piece"},
    "fried plantain": {"price": 800, "unit": "portion"},
    "zobo": {"price": 700, "unit": "bottle"},
}
# ============================================

# ---------- STORAGE (Upstash if set, else local files) ----------
def _redis(command):
    r = requests.post(UPSTASH_URL,
                      headers={"Authorization": "Bearer " + UPSTASH_TOKEN},
                      json=command, timeout=10)
    r.raise_for_status()
    return r.json().get("result")

def load_json(path, default):
    if UPSTASH_URL:
        val = _redis(["GET", KEY_PREFIX + os.path.basename(path)])
        return json.loads(val) if val else default
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default

def save_json(path, data):
    if UPSTASH_URL:
        _redis(["SET", KEY_PREFIX + os.path.basename(path), json.dumps(data)])
        return
    with open(path, "w") as f:
        json.dump(data, f, indent=2)

# ---------- WHATSAPP SENDING ----------
def send(to, text):
    try:
        r = requests.post(
            f"https://graph.facebook.com/{WA_API_VERSION}/{WA_PHONE_ID}/messages",
            headers={"Authorization": "Bearer " + WA_TOKEN},
            json={"messaging_product": "whatsapp", "recipient_type": "individual",
                  "to": to, "type": "text", "text": {"body": text[:4000]}},
            timeout=15)
        if r.status_code >= 300:
            print("WhatsApp send error:", r.status_code, r.text[:300], flush=True)
    except Exception as e:
        print("WhatsApp send exception:", e, flush=True)

def notify_owner(text):
    if OWNER_ID:
        send(OWNER_ID, text)

# ---------- TOOLS ----------
def get_menu():
    lines = [f"{n.title()}: ₦{v['price']} per {v['unit']}" for n, v in CATALOG.items()]
    return "\n".join(lines) + f"\nDelivery fee: ₦{BUSINESS['delivery_fee']}"

def place_order(customer_name, address, items, phone):
    total, lines = 0, []
    for it in items:
        name = it["name"].lower().strip()
        qty = int(it["quantity"])
        if name not in CATALOG:
            return f"ERROR: '{it['name']}' is not on the menu. Use get_menu to check."
        cost = CATALOG[name]["price"] * qty
        total += cost
        lines.append(f"{qty} x {name.title()} = ₦{cost}")
    total += BUSINESS["delivery_fee"]
    orders = load_json(ORDERS_FILE, [])
    orders.append({"time": datetime.now().isoformat(timespec="seconds"),
                   "phone": phone, "name": customer_name, "address": address,
                   "items": lines, "total": total, "status": "waiting for payment"})
    save_json(ORDERS_FILE, orders)
    n = len(orders)
    result = "ORDER SAVED.\n" + "\n".join(lines) + f"\nDelivery: ₦{BUSINESS['delivery_fee']}\nTOTAL: ₦{total}"
    notify_owner(f"🛒 NEW ORDER #{n}\nName: {customer_name}\nAddress: {address}\n{result}\nCustomer ID: {phone}\n\nWhen paid, send: /paid {n}")
    return result

def call_owner(reason, phone):
    alerts = load_json(ALERTS_FILE, [])
    alerts.append({"time": datetime.now().isoformat(timespec="seconds"),
                   "phone": phone, "reason": reason})
    save_json(ALERTS_FILE, alerts)
    notify_owner(f"🚨 CUSTOMER NEEDS YOU\nReason: {reason}\nCustomer ID: {phone}\n\nReply with:\n/reply {phone} your message")
    return "Owner has been alerted. Tell the customer the owner will reply soon."

def run_tool(name, args, phone):
    if name == "get_menu":
        return get_menu()
    if name == "place_order":
        return place_order(args["customer_name"], args["address"], args["items"], phone)
    if name == "call_owner":
        return call_owner(args["reason"], phone)
    return "Unknown tool"

tools = [
    {"type": "function", "function": {
        "name": "get_menu",
        "description": "Get the current menu with prices and delivery fee",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "place_order",
        "description": "Save a confirmed order. Only call AFTER the customer has confirmed the items, name and address.",
        "parameters": {"type": "object", "properties": {
            "customer_name": {"type": "string"},
            "address": {"type": "string"},
            "items": {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "quantity": {"type": "integer"}},
                "required": ["name", "quantity"]}}},
            "required": ["customer_name", "address", "items"]}}},
    {"type": "function", "function": {
        "name": "call_owner",
        "description": "Alert the human owner for complaints, refunds, custom requests, or anything you cannot handle",
        "parameters": {"type": "object", "properties": {"reason": {"type": "string"}},
                       "required": ["reason"]}}},
]

SYSTEM = {"role": "system", "content": f"""
You are the WhatsApp assistant for {BUSINESS['name']} in {BUSINESS['location']}.
Business hours: {BUSINESS['hours']}.
Delivery: {BUSINESS['delivery_info']}
Payment: {BUSINESS['payment']}

RULES:
- Reply in the SAME language the customer uses: English, Nigerian Pidgin, Yoruba, Hausa or Igbo.
- Keep replies short, warm and friendly, like a real shop assistant on WhatsApp.
- NEVER invent prices or items. Use get_menu for prices.
- To take an order, collect: items with quantities, customer name, and delivery address.
- Repeat the full order back and ask the customer to confirm BEFORE calling place_order.
- After place_order, show the total from the tool result and explain payment.
- For complaints, refunds, special requests or anything you are unsure about, use call_owner.
- Never promise anything outside the menu, hours and delivery info above.
"""}

# ---------- MEMORY ----------
def trim(msgs):
    if len(msgs) > 40:
        for i in range(len(msgs) - 30, len(msgs)):
            if msgs[i]["role"] == "user":
                return msgs[i:]
    return msgs

def add_to_memory(cid, text):
    mem = load_json(MEMORY_FILE, {})
    mem.setdefault(cid, []).append({"role": "assistant", "content": text})
    save_json(MEMORY_FILE, mem)

def reply(phone, text):
    memory = load_json(MEMORY_FILE, {})
    msgs = memory.get(phone, [])
    msgs.append({"role": "user", "content": text})
    for step in range(6):
        r = client.chat.completions.create(model=MODEL, messages=[SYSTEM] + msgs, tools=tools)
        msg = r.choices[0].message
        if not msg.tool_calls:
            msgs.append({"role": "assistant", "content": msg.content})
            memory[phone] = trim(msgs)
            save_json(MEMORY_FILE, memory)
            return msg.content
        msgs.append({"role": "assistant", "content": msg.content or "",
                     "tool_calls": [{"id": c.id, "type": "function",
                                     "function": {"name": c.function.name,
                                                  "arguments": c.function.arguments or "{}"}}
                                    for c in msg.tool_calls]})
        for call in msg.tool_calls:
            args = json.loads(call.function.arguments or "{}")
            result = run_tool(call.function.name, args, phone)
            print(f"   tool: {call.function.name}", flush=True)
            msgs.append({"role": "tool", "tool_call_id": call.id, "content": result})
    return "Sorry, make I call the owner to help you."

# ---------- OWNER COMMANDS ----------
def owner_command(text):
    parts = text.split(maxsplit=2)
    cmd = parts[0]
    if cmd == "/reply" and len(parts) == 3:
        send(parts[1], parts[2])
        add_to_memory(parts[1], "(Owner said) " + parts[2])
        return "✅ Sent."
    if cmd in ("/paid", "/delivered") and len(parts) >= 2:
        orders = load_json(ORDERS_FILE, [])
        try:
            o = orders[int(parts[1]) - 1]
        except Exception:
            return "Order number not found."
        if cmd == "/paid":
            o["status"] = "paid"
            msg = "✅ We don receive your payment. Your food dey prepared now. Thank you!"
        else:
            o["status"] = "delivered"
            msg = "🛵 Your order don dey delivered. Enjoy! Thank you."
        save_json(ORDERS_FILE, orders)
        send(o["phone"], msg)
        add_to_memory(o["phone"], msg)
        return f"✅ Order #{parts[1]} marked {o['status']}. Customer informed."
    if cmd == "/orders":
        all_o = load_json(ORDERS_FILE, [])
        if not all_o:
            return "No orders yet."
        return "\n".join(f"#{i+1} {o['name']} ₦{o['total']} - {o['status']}"
                         for i, o in enumerate(all_o) if i >= len(all_o) - 5)
    return "Commands:\n/orders\n/paid 1\n/delivered 1\n/reply ID message"

# ---------- WEBHOOK SECURITY ----------
def valid_signature(raw_body, header):
    """Meta signs the raw body with HMAC-SHA256 using the app secret."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(APP_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256="):])

# ---------- HANDLING ONE MESSAGE ----------
LOCK = threading.Lock()   # one message at a time, so saved data never clashes
SEEN = set()              # message IDs already handled (Meta can send duplicates)

def process(wa_id, text):
    text = text.strip()
    if text == "/whoami":
        send(wa_id, f"Your WhatsApp ID is: {wa_id}")
        return
    if text.startswith("/") and OWNER_ID and wa_id == OWNER_ID:
        try:
            send(wa_id, owner_command(text))
        except Exception as e:
            print("Owner command error:", e, flush=True)
            send(wa_id, "Command failed. Check the server logs.")
        return
    try:
        answer = reply(wa_id, text)
    except Exception as e:
        print("Error:", e, flush=True)
        answer = "Sorry, small network wahala. Abeg try again."
    send(wa_id, answer)

def handle_event(data):
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                mid = m.get("id")
                if mid in SEEN:
                    continue
                SEEN.add(mid)
                if len(SEEN) > 5000:
                    SEEN.clear()
                wa_id = m.get("from", "")
                if m.get("type") != "text":
                    send(wa_id, "Abeg send text message only for now.")
                    continue
                text = m["text"]["body"]
                print(f"msg from {wa_id}: {text}", flush=True)
                with LOCK:
                    process(wa_id, text)

# ---------- WEB SERVER ----------
class Handler(BaseHTTPRequestHandler):
    def _reply(self, code, body):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path == "/webhook":
            mode = q.get("hub.mode", [""])[0]
            token = q.get("hub.verify_token", [""])[0]
            challenge = q.get("hub.challenge", [""])[0]
            if mode == "subscribe" and token == VERIFY_TOKEN:
                self._reply(200, challenge)
            else:
                self._reply(403, "Forbidden")
        else:
            self._reply(200, "WhatsApp bot is running")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        if urlparse(self.path).path != "/webhook":
            self._reply(404, "Not found")
            return
        if not valid_signature(raw, self.headers.get("X-Hub-Signature-256")):
            print("Rejected: bad signature", flush=True)
            self._reply(401, "Invalid signature")
            return
        self._reply(200, "ok")   # answer Meta fast, then do the slow AI work
        try:
            data = json.loads(raw)
        except Exception:
            return
        threading.Thread(target=handle_event, args=(data,), daemon=True).start()

    def log_message(self, *args):
        pass

if __name__ == "__main__":
    print("WhatsApp bot started. Owner alerts:", "ON" if OWNER_ID else "OFF", flush=True)
    port = int(os.environ.get("PORT", "8000"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
