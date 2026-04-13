import os
import json
import logging
import asyncio
from pathlib import Path

import httpx
from telegram import Update, WebAppInfo, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN         = os.environ["BOT_TOKEN"]
WEBAPP_URL        = os.environ["WEBAPP_URL"]
RETAILCRM_URL     = os.environ["RETAILCRM_URL"].rstrip("/")
RETAILCRM_API_KEY = os.environ["RETAILCRM_API_KEY"]
SUPABASE_URL      = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY      = os.environ.get("SUPABASE_KEY", "")
ALERT_THRESHOLD   = int(os.environ.get("ALERT_THRESHOLD", "50000"))
POLL_INTERVAL     = int(os.environ.get("POLL_INTERVAL", "30"))    # seconds

USERS_FILE    = Path("/app/data/users.json")
SINCE_ID_FILE = Path("/app/data/since_id.txt")


# ── Persistent storage ───────────────────────────────────────

def load_users() -> set[int]:
    USERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if USERS_FILE.exists():
        return set(json.loads(USERS_FILE.read_text()))
    return set()

def save_users(users: set[int]):
    USERS_FILE.write_text(json.dumps(list(users)))

def load_since_id() -> int:
    if SINCE_ID_FILE.exists():
        return int(SINCE_ID_FILE.read_text().strip())
    return 0

def save_since_id(since_id: int):
    SINCE_ID_FILE.write_text(str(since_id))


registered_users: set[int] = load_users()


# ── Telegram helpers ─────────────────────────────────────────

def dashboard_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📊 Открыть дашборд", web_app=WebAppInfo(url=WEBAPP_URL)),
    ]])


async def broadcast(app: Application, text: str):
    dead = set()
    for chat_id in list(registered_users):
        try:
            await app.bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown")
        except Exception as e:
            logger.warning("Cannot send to %s: %s", chat_id, e)
            dead.add(chat_id)
    if dead:
        registered_users.difference_update(dead)
        save_users(registered_users)


# ── Telegram handlers ────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat_id = update.effective_chat.id
    is_new = chat_id not in registered_users
    if is_new:
        registered_users.add(chat_id)
        save_users(registered_users)
        logger.info("New user: %s (%s)", user.first_name, chat_id)

    greeting = "Добро пожаловать" if is_new else "С возвращением"
    await update.message.reply_text(
        f"*{greeting}, {user.first_name}!*\n\n"
        f"Вы подключены к системе мониторинга *GBC Analytics*.\n\n"
        f"*Что я умею:*\n"
        f"• Отслеживаю новые заказы в RetailCRM каждые {POLL_INTERVAL} сек\n"
        f"• Мгновенно уведомляю о заказах свыше *{ALERT_THRESHOLD:,} ₸*\n"
        f"• Синхронизирую данные с дашбордом в реальном времени\n\n"
        f"*Доступные команды:*\n"
        f"/dashboard — открыть аналитику\n"
        f"/status — статус системы\n",
        parse_mode="Markdown",
        reply_markup=dashboard_keyboard(),
    )


async def dashboard_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "*GBC Analytics — Дашборд*\n\nОткройте дашборд для просмотра аналитики по заказам:",
        parse_mode="Markdown",
        reply_markup=dashboard_keyboard(),
    )


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    since_id = load_since_id()
    await update.message.reply_text(
        f"*Статус системы*\n\n"
        f"• Мониторинг: работает\n"
        f"• Интервал проверки: каждые *{POLL_INTERVAL} сек*\n"
        f"• Порог уведомлений: *{ALERT_THRESHOLD:,} ₸*\n"
        f"• Подписчиков: *{len(registered_users)}*\n"
        f"• Последняя запись истории: *#{since_id}*",
        parse_mode="Markdown",
    )


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"*Подписчики*\n\nАктивных подписчиков: *{len(registered_users)}*",
        parse_mode="Markdown",
    )


# ── Supabase sync ────────────────────────────────────────────

def transform_order(order: dict) -> dict:
    items = order.get("items", [])
    total = sum(
        (i.get("quantity") or 1) * float(i.get("initialPrice") or 0)
        for i in items
    ) or float(order.get("summ") or 0)
    delivery = order.get("delivery", {})
    city = delivery.get("address", {}).get("city", "")
    return {
        "retailcrm_id": order.get("id"),
        "first_name":   order.get("firstName", ""),
        "last_name":    order.get("lastName", ""),
        "phone":        order.get("phone", ""),
        "email":        order.get("email", ""),
        "status":       order.get("status", ""),
        "city":         city,
        "total_amount": total,
    }


async def upsert_supabase(client: httpx.AsyncClient, rows: list[dict]):
    if not SUPABASE_URL or not SUPABASE_KEY or not rows:
        return
    try:
        resp = await client.post(
            f"{SUPABASE_URL}/rest/v1/orders?on_conflict=retailcrm_id",
            headers={
                "apikey":        SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type":  "application/json",
                "Prefer":        "resolution=merge-duplicates",
            },
            json=rows,
        )
        resp.raise_for_status()
        logger.info("Supabase upserted %d rows", len(rows))
    except Exception as e:
        logger.error("Supabase upsert error: %s", e)


# ── RetailCRM polling ────────────────────────────────────────

def calc_total(order: dict) -> float:
    items = order.get("items", [])
    return sum(
        (i.get("quantity") or 1) * float(i.get("initialPrice") or 0)
        for i in items
    )


async def poll_retailcrm(app: Application):
    """
    Polls /api/v5/orders/history every POLL_INTERVAL seconds.
    Uses sinceId to fetch only new changes since the last check.
    Sends Telegram alert for newly created orders above ALERT_THRESHOLD.
    """
    since_id = load_since_id()
    initial_sync = since_id == 0   # first run — sync only, no alerts
    logger.info("Polling started | sinceId=%d | interval=%ds", since_id, POLL_INTERVAL)

    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            try:
                params = {
                    "apiKey": RETAILCRM_API_KEY,
                    "limit": 100,
                }
                if since_id:
                    params["filter[sinceId]"] = since_id

                resp = await client.get(
                    f"{RETAILCRM_URL}/api/v5/orders/history",
                    params=params,
                )
                resp.raise_for_status()
                data = resp.json()

                if not data.get("success"):
                    logger.error("RetailCRM error: %s", data)
                    await asyncio.sleep(POLL_INTERVAL)
                    continue

                history = data.get("history", [])
                logger.info("History records received: %d", len(history))

                new_since_id = since_id
                alerted_order_ids: set = set()
                supabase_rows: list = []
                seen_order_ids: set = set()

                for record in history:
                    # Track the latest sinceId
                    record_id = record.get("id", 0)
                    if record_id > new_since_id:
                        new_since_id = record_id

                    order = record.get("order", {})
                    order_id = order.get("id")
                    if not order_id:
                        continue

                    # Collect unique orders for Supabase sync
                    if order_id not in seen_order_ids and order.get("items"):
                        seen_order_ids.add(order_id)
                        supabase_rows.append(transform_order(order))

                    # Only alert on order creation events:
                    # new order = field "status" with oldValue null
                    if record.get("field") != "status" or record.get("oldValue") is not None:
                        continue

                    if order_id in alerted_order_ids:
                        continue

                    total = calc_total(order)
                    logger.info("New order #%s total=%.0f ₸", order.get("number", "?"), total)

                    if total >= ALERT_THRESHOLD and not initial_sync:
                        alerted_order_ids.add(order_id)
                        city = order.get("delivery", {}).get("address", {}).get("city", "")
                        city_line = f"📍 *Город:* {city}\n" if city else ""
                        first = order.get("firstName", "")
                        last = order.get("lastName", "")
                        client_name = f"{first} {last}".strip() or "—"
                        order_num = order.get("number", order.get("id", "?"))
                        msg = (
                            f"💼 *Новый крупный заказ*\n"
                            f"{'─' * 24}\n"
                            f"🆔 *Заказ №{order_num}*\n"
                            f"👤 *Клиент:* {client_name}\n"
                            f"{city_line}"
                            f"💰 *Сумма:* {total:,.0f} ₸\n"
                            f"{'─' * 24}\n"
                            f"Порог уведомления: {ALERT_THRESHOLD:,} ₸"
                        )
                        asyncio.create_task(broadcast(app, msg))

                # Sync all changed orders to Supabase
                if supabase_rows:
                    await upsert_supabase(client, supabase_rows)

                if new_since_id != since_id:
                    since_id = new_since_id
                    initial_sync = False
                    save_since_id(since_id)

            except Exception as e:
                logger.error("Polling error: %s", e)

            await asyncio.sleep(POLL_INTERVAL)


# ── App setup ────────────────────────────────────────────────

async def post_init(app: Application):
    await app.bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="📊 Дашборд", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    asyncio.create_task(poll_retailcrm(app))
    logger.info(
        "Bot ready | users=%d | threshold=%d ₸ | poll every %ds",
        len(registered_users), ALERT_THRESHOLD, POLL_INTERVAL,
    )


def main():
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )
    app.add_handler(CommandHandler("start",     start))
    app.add_handler(CommandHandler("dashboard", dashboard_cmd))
    app.add_handler(CommandHandler("status",    status_cmd))
    app.add_handler(CommandHandler("users",     users_cmd))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
