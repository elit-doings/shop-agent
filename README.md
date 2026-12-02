Shop Agent: an AI sales assistant for small businesses
A chat assistant that answers customers, takes orders, and keeps the shop owner in control. Built for small businesses in Nigeria that sell through chat apps. It replies in English, Nigerian Pidgin, Yoruba, Hausa and Igbo.
Try it live: @Vickys_kitchen_bot on Telegram Demo video: https://youtube.com/shorts/1G1RYBFEK_g?si=TN4C-cK1mmQOvVEM
Note: the demo runs on a free hosting plan, so the first reply after a quiet period can be slow.
�

The problem
Small shops lose sales when the owner is busy or offline. Customers ask "wetin una dey sell?", wait too long, and go to another seller. Hiring someone to watch chats all day is costly.
What it does
Answers customer questions about the menu, prices, hours, delivery and payment.
Takes orders step by step. It collects items, name and address, repeats the order back, and saves it only after the customer confirms.
Never invents prices. The AI reads the menu through a tool, and the order total is calculated by code, not by the AI.
Replies in the customer's language, including Pidgin, Yoruba, Hausa and Igbo.
Remembers each customer so a returning customer does not start from zero.
Alerts the owner on Telegram for new orders and for complaints or requests the bot should not handle.
Lets the owner act from the chat:
Command
What it does
/orders
Shows the last 5 orders
/paid 3
Marks order #3 as paid and messages the customer
/delivered 3
Marks order #3 as delivered and messages the customer
/reply <customer_id> message
Sends the owner's message to a customer through the bot
How it works
Customer (Telegram)
        |
        v
   bot.py  ----->  LLM with tools (Groq)
   (Render)         - get_menu
        |           - place_order
        |           - call_owner
        v
 Upstash Redis  (orders, customer memory, owner alerts)
        |
        v
 Owner alerts and commands (Telegram)
The bot polls the Telegram Bot API for new messages.
Each message goes to the model along with that customer's history and a system prompt that holds the business rules.
The model can call tools. The code runs them and returns the result to the model, which loops until it has a final answer.
Orders, memory and alerts are saved in Upstash Redis through its REST API, so data survives server restarts.
Tech stack
Python (requests, groq)
LLM: Groq API, model openai/gpt-oss-120b, with tool calling
Channel: Telegram Bot API (long polling)
Hosting: Render (web service)
Storage: Upstash Redis (REST API), with a local JSON file fallback for local runs
Design decisions
Totals are computed in code. Language models can make arithmetic or pricing mistakes, so prices come from the catalog and the code does the sums.
Confirmation before saving. The prompt and the tool description require the customer to confirm the order first.
Human handoff. Complaints, refunds and unusual requests go to the owner instead of the bot guessing.
Safe database reads. If the database cannot be read, the bot raises an error instead of treating the data as empty, so it never overwrites real orders with a blank list.
Secrets in environment variables. No keys live in the code.
Run it yourself
Create a Telegram bot with @BotFather and copy the token.
Get a Groq API key.
(Optional) Create a free Upstash Redis database and copy the REST URL and token. Without it, data is saved in a local data/ folder.
Install and run:
pip install -r requirements.txt

export GROQ_API_KEY="your-groq-key"
export TELEGRAM_TOKEN="your-bot-token"
export OWNER_CHAT_ID="your-telegram-chat-id"      # send /whoami to your bot to get it
export UPSTASH_REDIS_REST_URL="..."               # optional
export UPSTASH_REDIS_REST_TOKEN="..."             # optional

python bot.py
To use it for another business, edit the BUSINESS and CATALOG blocks at the top of bot.py.
Limitations (honest list)
Payments are manual. The owner confirms payment with /paid. There is no payment gateway yet.
Free hosting is for demos. A paying client would need an always-on plan.
Customer memory is stored in one record. Fine for a small shop, but it should be split per customer to scale.
No automated tests yet.
Telegram only for now. WhatsApp is the main channel for the target market.
Roadmap
[ ]
WhatsApp Business integration
[ ]
Payment link or automatic payment confirmation
[ ]
One database record per customer
[ ]
Daily sales summary sent to the owner
[ ]
Automated tests for order totals and owner commands
[ ]
Config file so a new business can be launched without editing code
Security
Never commit API keys, bot tokens or customer data. Keep them in environment variables and rotate any key that is ever exposed.
Author
Built by Mayamba Simon Victor. Contact: victorsimon2219@gmail.com
