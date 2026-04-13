"""
Step 1: Import 50 mock orders into RetailCRM via API.
Usage: python scripts/1_import_to_retailcrm.py
"""

import json
import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

RETAILCRM_URL = os.environ["RETAILCRM_URL"].rstrip("/")
RETAILCRM_API_KEY = os.environ["RETAILCRM_API_KEY"]


def create_order(order: dict) -> dict:
    total = sum(item["quantity"] * item["initialPrice"] for item in order["items"])

    payload = {
        "firstName": order["firstName"],
        "lastName": order["lastName"],
        "phone": order["phone"],
        "email": order["email"],
        "status": order["status"],
        "items": [
            {
                "productName": item["productName"],
                "quantity": item["quantity"],
                "initialPrice": item["initialPrice"],
            }
            for item in order["items"]
        ],
        "delivery": order["delivery"],
        "customFields": order.get("customFields", {}),
    }

    resp = requests.post(
        f"{RETAILCRM_URL}/api/v5/orders/create",
        params={"apiKey": RETAILCRM_API_KEY},
        data={"order": json.dumps(payload)},
    )
    resp.raise_for_status()
    result = resp.json()

    if not result.get("success"):
        raise RuntimeError(f"RetailCRM error: {result}")

    return {"retailcrm_id": result["id"], "total": total}


def main():
    with open("mock_orders.json", encoding="utf-8") as f:
        orders = json.load(f)

    print(f"Importing {len(orders)} orders into RetailCRM...")

    for i, order in enumerate(orders, 1):
        try:
            result = create_order(order)
            print(f"[{i:02d}/50] OK — id={result['retailcrm_id']}  total={result['total']:,} ₸")
        except Exception as e:
            print(f"[{i:02d}/50] ERROR — {order['firstName']} {order['lastName']}: {e}")

        # RetailCRM free plan: max ~5 req/s
        time.sleep(0.3)

    print("Done.")


if __name__ == "__main__":
    main()
