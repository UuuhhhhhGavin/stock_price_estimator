"""Check whether Alpaca paper credentials authenticate to an active account."""

import http.client
import json
import os
import sys


def main():
    key = os.environ.get("ALPACA_API_KEY")
    secret = os.environ.get("ALPACA_SECRET_KEY")
    if not key or not secret:
        print("Missing ALPACA_API_KEY or ALPACA_SECRET_KEY.", file=sys.stderr)
        return 1

    connection = http.client.HTTPSConnection("paper-api.alpaca.markets", timeout=15)
    try:
        connection.request(
            "GET",
            "/v2/account",
            headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
        )
        response = connection.getresponse()
        if response.status != 200:
            print(f"Paper account request failed (HTTP {response.status}).", file=sys.stderr)
            return 1
        account = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError):
        print("Paper account request failed or returned invalid JSON.", file=sys.stderr)
        return 1
    finally:
        connection.close()

    if not isinstance(account, dict) or (
        account.get("status") != "ACTIVE"
        or account.get("trading_blocked") is not False
        or account.get("account_blocked") is not False
    ):
        print("Paper account is not active and unblocked, or its response is incomplete.", file=sys.stderr)
        return 1

    print("Paper credentials authenticated; account is active and unblocked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
