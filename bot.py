import os, json, time, threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from groq import Groq

GROQ_API_KEY = os.environ["GROQ_API_KEY"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
OWNER_ID = os.environ.get("OWNER_CHAT_ID", "")
DATA_DIR = os.environ.get("DATA_DIR", "data")
MODEL = os.environ.get("MODEL", "openai/gpt-oss-120b")
os.makedirs(DATA_DIR, exist_ok=True)

MEMORY_FILE = f"{DATA_DIR}/customers.json"
ORDERS_FILE = f"{DATA_DIR}/orders.json"
ALERTS_FILE = f"{DATA_DIR}/owner_alerts.json"
API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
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

UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

def _redis(command):
    r = requests.post(UPSTASH_URL,
                      headers={"Authorization": "Bearer " + UPSTASH_TOKEN},
                      json=command, timeout=10)
    r.raise_for_status()
    return r.json().get("result")

def load_json(path, default):
    if UPSTASH_URL:
        val = _redis(["GET", os.path.basename(path)])
        return json.loads(val) if val else default
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default

def save_json(path, data):
    if UPSTASH_URL:
        _redis(["SET", os.path.basename(path), json.dumps(data)])
        return
    with open(path, "w") as f:
        json.dump(data, f, indent=2)

def send(chat_id, text):
    requests.post(f"{API}/sendMessage", json={"chat_id": chat_id, "text": text})

def notify_owner(text):
    if OWNER_ID:
        send(OWNER_ID, text)

# ---------- TOOLS ----------
def get_menu():
    lines = [f"{n.title()}: ₦{v['price']} per {v['unit']}" for n, v in CATALOG.items()]
    return "\n".join(lines) + f"\nDelivery fee: ₦{BUSINESS['delivery_fee']}"

def validate_quantity(raw_qty):

    if raw_qty is None or isinstance(raw_qty, bool):
        return False

    if isinstance(raw_qty, int):
        qty = raw_qty

    elif isinstance(raw_qty, str):
        raw_qty = raw_qty.strip()

        if raw_qty.isdecimal():
            qty = int(raw_qty)
        else:
            return False

    else:
        return False

    return qty > 0


def place_order(customer_name, address, items, phone):
    total, lines = 0, []

    for it in items:
        name = it["name"].lower().strip()

        # Validate quantity
        raw_qty = it.get("quantity")

        if not validate_quantity(raw_qty):
            return (
                f"ERROR: Quantity for '{it['name']}' "
                "must be a positive integer."
            )

        # Convert validated quantity
        qty = int(raw_qty.strip()) if isinstance(raw_qty, str) else raw_qty

        if name not in CATALOG:
            return f"ERROR: '{it['name']}' is not on the menu. Use get_menu to check."

        cost = CATALOG[name]["price"] * qty
        total += cost
        lines.append(f"{qty} x {name.title()} = ₦{cost}")

    total += BUSINESS["delivery_fee"]

    orders = load_json(ORDERS_FILE, [])
    orders.append({
        "time": datetime.now().isoformat(timespec="seconds"),
        "phone": phone,
        "name": customer_name,
        "address": address,
        "items": lines,
        "total": total,
        "status": "waiting for payment"
    })

    save_json(ORDERS_FILE, orders)

    n = len(orders)

    result = (
        "ORDER SAVED.\n"
        + "\n".join(lines)
        + f"\nDelivery: ₦{BUSINESS['delivery_fee']}\nTOTAL: ₦{total}"
    )

    notify_owner(
        f"🛒 NEW ORDER #{n}\nName: {customer_name}\n"
        f"Address: {address}\n{result}\nCustomer ID: {phone}\n\n"
        f"When paid, send: /paid {n}"
    )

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

# ---------- HEALTH PAGE (some hosts need a web port) ----------
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running")
    def log_message(self, *a):
        pass

if os.environ.get("PORT"):
    srv = HTTPServer(("0.0.0.0", int(os.environ["PORT"])), Health)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

# ---------- MAIN LOOP ----------
print("Bot started. Owner alerts:", "ON" if OWNER_ID else "OFF", flush=True)
offset = None
while True:
    try:
        r = requests.get(f"{API}/getUpdates",
                         params={"timeout": 30, "offset": offset}, timeout=40).json()
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            m = u.get("message")
            if not m or "text" not in m:
                continue
            chat_id = str(m["chat"]["id"])
            text = m["text"]
            print(f"msg from {chat_id}: {text}", flush=True)
            if text == "/start":
                send(chat_id, f"Welcome to {BUSINESS['name']}! 👋 How fit I help you?")
                continue
            if text == "/whoami":
                send(chat_id, f"Your chat ID is: {chat_id}")
                continue
            if text.startswith("/") and chat_id == OWNER_ID:
                send(chat_id, owner_command(text))
                continue
            requests.post(f"{API}/sendChatAction", json={"chat_id": chat_id, "action": "typing"})
            try:
                answer = reply(chat_id, text)
            except Exception as e:
                print("Error:", e, flush=True)
                answer = "Sorry, small network wahala. Abeg try again."
            send(chat_id, answer)
    except KeyboardInterrupt:
        break
    except Exception as e:
        print("Network issue:", e, flush=True)
        time.sleep(3)
