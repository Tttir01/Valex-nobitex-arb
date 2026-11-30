"""Read-only authenticated account access for Wallex and Nobitex.

This module deliberately exposes balances and order reconciliation only.
It does not create, cancel, amend, withdraw, or transfer assets.
"""
from __future__ import annotations

import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from config import (
    WALLEX_API_KEY, WALLEX_BASE, NOBITEX_API_KEY, NOBITEX_BASE, HTTP_TIMEOUT,
)


class AccountAPIError(RuntimeError):
    pass


def _json_request(url: str, headers: dict, method: str = "GET",
                  payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=HTTP_TIMEOUT) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise AccountAPIError(f"HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise AccountAPIError(f"Account API request failed: {exc}") from exc
    if not isinstance(result, dict):
        raise AccountAPIError("Unexpected API response shape")
    return result


def _require_wallex_ok(data: dict) -> dict:
    if data.get("success") is not True:
        raise AccountAPIError(data.get("message") or data.get("error") or "Wallex API rejected request")
    return data.get("result") or {}


def _require_nobitex_ok(data: dict) -> dict:
    if data.get("status") != "ok":
        raise AccountAPIError(data.get("message") or data.get("code") or "Nobitex API rejected request")
    return data


class WallexAccount:
    def __init__(self):
        self.base = WALLEX_BASE.rstrip("/")
        self.api_key = WALLEX_API_KEY

    def _get(self, path: str, params: dict | None = None) -> dict:
        if not self.api_key:
            raise AccountAPIError("WALLEX_API_KEY is not configured")
        query = "?" + urlencode(params) if params else ""
        return _json_request(self.base + path + query, {
            "Accept": "application/json", "X-API-Key": self.api_key,
        })

    def balances(self) -> dict:
        result = _require_wallex_ok(self._get("/v1/account/balances"))
        balances = result.get("balances")
        if not isinstance(balances, dict):
            raise AccountAPIError("Wallex balance response has no balances map")
        return balances

    def open_orders(self, symbol: str | None = None) -> list[dict]:
        params = {"symbol": symbol} if symbol else None
        result = _require_wallex_ok(self._get("/v1/account/openOrders", params))
        orders = result.get("orders", [])
        if not isinstance(orders, list):
            raise AccountAPIError("Wallex open-orders response is invalid")
        return orders

    def order_status(self, client_order_id: str) -> dict:
        if not client_order_id:
            raise ValueError("client_order_id is required")
        return _require_wallex_ok(self._get(
            "/v1/account/orders/" + client_order_id
        ))


class NobitexAccount:
    def __init__(self):
        self.base = NOBITEX_BASE.rstrip("/")
        self.api_key = NOBITEX_API_KEY

    def _headers(self) -> dict:
        if not self.api_key:
            raise AccountAPIError("NOBITEX_API_KEY is not configured")
        return {
            "Accept": "application/json", "Content-Type": "application/json",
            "Authorization": "Token " + self.api_key,
        }

    def _get(self, path: str, params: dict | None = None) -> dict:
        query = "?" + urlencode(params) if params else ""
        return _require_nobitex_ok(_json_request(
            self.base + path + query, self._headers()
        ))

    def _readonly_post(self, path: str, payload: dict) -> dict:
        # The only POST currently allowed here is Nobitex order-status lookup.
        if path != "/market/orders/status":
            raise AccountAPIError("POST is blocked except read-only order status lookup")
        return _require_nobitex_ok(_json_request(
            self.base + path, self._headers(), "POST", payload
        ))

    def balances(self) -> list[dict]:
        data = self._get("/users/wallets/list")
        wallets = data.get("wallets")
        if not isinstance(wallets, list):
            raise AccountAPIError("Nobitex wallet response has no wallets list")
        return wallets

    def open_orders(self, src_currency: str | None = None,
                    dst_currency: str | None = None) -> list[dict]:
        params = {"status": "open"}
        if src_currency:
            params["srcCurrency"] = src_currency.lower()
        if dst_currency:
            params["dstCurrency"] = dst_currency.lower()
        data = self._get("/market/orders/list", params)
        orders = data.get("orders", [])
        if not isinstance(orders, list):
            raise AccountAPIError("Nobitex orders response is invalid")
        return orders

    def order_status(self, order_id: int | None = None,
                     client_order_id: str | None = None) -> dict:
        if order_id is None and not client_order_id:
            raise ValueError("order_id or client_order_id is required")
        payload = {}
        if order_id is not None:
            payload["id"] = int(order_id)
        if client_order_id:
            payload["clientOrderId"] = client_order_id
        data = self._readonly_post("/market/orders/status", payload)
        order = data.get("order")
        if not isinstance(order, dict):
            raise AccountAPIError("Nobitex order-status response is invalid")
        return order
