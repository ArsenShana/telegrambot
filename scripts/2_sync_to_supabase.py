"""
Step 2: Pull orders from RetailCRM API and store them in Supabase.
Uses /api/v5/orders/history with sinceId to fetch only new/changed orders.
Usage: python scripts/2_sync_to_supabase.py
"""

import os
import json
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

RETAILCRM_URL     = os.environ["RETAILCRM_URL"].rstrip("/")
RETAILCRM_API_KEY = os.environ["RETAILCRM_API_KEY"]
SUPABASE_URL      = os.environ["SUPABASE_URL"]
SUPABASE_KEY      = os.environ["SUPABASE_KEY"]
ALERT_THRESHOLD   = int(os.environ.get("ALERT_THRESHOLD", "50000"))

SINCE_ID_FILE = Path(".since_id")


def load_since_id() -> int:
    if SINCE_ID_FILE.exists():
        return int(SINCE_ID_FILE.read_text().strip())
    return 0


def save_since_id(since_id: int):
    SINCE_ID_FILE.write_text(str(since_id))


def fetch_history(since_id: int) -> list[dict]:
    """Fetch order history records from RetailCRM starting from since_id."""
    all_records = []
    params = {
        "apiKey": RETAILCRM_API_KEY,
        "limit": 100,
    }
    if since_id:
        params["filter[sinceId]"] = since_id

    resp = requests.get(f"{RETAILCRM_URL}/api/v5/orders/history", params=params)
    resp.raise_for_status()
    data = resp.json()

    if not data.get("success"):
        raise RuntimeError(f"RetailCRM error: {data}")

    all_records.extend(data.get("history", []))
    return all_records


def transform(order: dict) -> dict:
    items = order.get("items", [])
    total = sum(
        (item.get("quantity") or 1) * float(item.get("initialPrice") or 0)
        for item in items
    )

    delivery = order.get("delivery", {})
    address = delivery.get("address", {})
    city = address.get("city", "")

    custom = order.get("customFields", {})
    if isinstance(custom, list):
        custom = {item["code"]: item["value"] for item in custom if "code" in item}
    utm_source = custom.get("utm_source", "")

    return {
        "retailcrm_id": order.get("id"),
        "first_name":   order.get("firstName", ""),
        "last_name":    order.get("lastName", ""),
        "phone":        order.get("phone", ""),
        "email":        order.get("email", ""),
        "status":       order.get("status", ""),
        "city":         city,
        "utm_source":   utm_source,
        "total_amount": total,
    }


def upsert_to_supabase(rows: list[dict]):
    resp = requests.post(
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
    return resp


def send_telegram_alert(row: dict):
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id   = os.environ.get("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        return
    msg = (
        f"🔥 Крупный заказ!\n"
        f"👤 {row['first_name']} {row['last_name']}\n"
        f"💰 {row['total_amount']:,.0f} ₸\n"
        f"📍 {row['city']}"
    )
    requests.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={"chat_id": chat_id, "text": msg},
    )


def main():
    since_id = load_since_id()
    print(f"Fetching order history from RetailCRM (sinceId={since_id})...")

    records = fetch_history(since_id)
    print(f"  Got {len(records)} history records")

    if not records:
        print("  No new changes.")
        return

    # Find max sinceId from this batch
    new_since_id = max(r.get("id", 0) for r in records)

    # Collect unique orders from history (only new order creations)
    seen_order_ids: set = set()
    rows = []
    new_orders = []

    for record in records:
        order = record.get("order", {})
        order_id = order.get("id")
        if not order_id or order_id in seen_order_ids:
            continue
        seen_order_ids.add(order_id)
        row = transform(order)
        rows.append(row)
        # Alert only for newly created orders: field "status" with oldValue null
        if record.get("field") == "status" and record.get("oldValue") is None:
            new_orders.append(row)

    if rows:
        print(f"Upserting {len(rows)} orders into Supabase...")
        upsert_to_supabase(rows)
        print("  Done.")

    # Telegram alerts for new big orders only
    big_orders = [r for r in new_orders if r["total_amount"] >= ALERT_THRESHOLD]
    for r in big_orders:
        send_telegram_alert(r)
        print(f"  Alert sent: {r['first_name']} {r['last_name']} — {r['total_amount']:,.0f} ₸")
    if big_orders:
        print(f"  Telegram: {len(big_orders)} alerts sent.")

    save_since_id(new_since_id)
    print(f"  sinceId saved: {new_since_id}")


if __name__ == "__main__":
    main()
