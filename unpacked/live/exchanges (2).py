"""
Order-placement clients for Wallex and Nobitex.

All private endpoints and signing details are driven by config so a
single line change in .env / config.py adapts to each exchange's
exact API without touching the logic below.

! Before going live, verify the exact private-endpoint paths and
  signature scheme with each exchange's official API docs / support.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from config import (
    WALLEX_API_KEY,
    WALLEX_SECRET,
    WALLEX_BASE,
    WALLEX_DEPTH_PATH,
    WALLEX_ORDER_PATH,
    NOBITEX_API_KEY,
    NOBITEX_BASE,
    NOBITEX_DEPTH_PATH,
    NOBITEX_ORDER_PATH,
    HTTP_TIMEOUT,
)

log = logging.getLogger("live.exchanges")


@dataclass
class OrderResult:
    ok: bool
    exchange: str
    side: str
    symbol: str
    price: float
    amount: float
    order_id: Optional[str] = None
    raw: dict = field(default_factory=dict)
    error: str = ""


# ── Wallex ──────────────────────────────────────────────────────────────────

class WallexClient:
    """
    Auth headers:
      X-API-Key        : api key
      X-Auth-Timestamp : unix ms
      X-Auth-Signature : HMAC-SHA512(secret, method+path+ts+body_sha512)
    """

    def __init__(self) -> None:
        self.base = WALLEX_BASE.rstrip("/")
        self.api_key = WALLEX_API_KEY
        self.secret = WALLEX_SECRET

    def _signature(self, method: str, path: str, ts_ms: str, body: str) -> str:
        body_hash = hashlib.sha512(body.encode()).hexdigest()
        msg = f"{method}{path}{ts_ms}{body_hash}".encode()
        return hmac.new(self.secret.encode(), msg, hashlib.sha512).hexdigest()

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        body = json.dumps(payload, separators=(",", ":")) if payload else ""
        ts_ms = str(int(time.time() * 1000))
        sig = self._signature(method, path, ts_ms, body)

        headers = {
            "Content-Type": "application/json",
            "X-API-Key": self.api_key,
            "X-Auth-Timestamp": ts_ms,
            "X-Auth-Signature": sig,
        }
        if body:
            headers["Content-Length"] = str(len(body))

        url = f"{self.base}{path}"
        req = Request(url, data=body.encode() if body else None,
                      headers=headers, method=method)
        try:
            with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return json.loads(resp.read())
        except HTTPError as e:
            err = e.read().decode()[:400]
            log.error("Wallex %s %s -> HTTP %s: %s", method, path, e.code, err)
            return {"ok": False, "error": f"HTTP {e.code}: {err}"}
        except Exception as e:
            log.error("Wallex %s %s -> %s", method, path, e)
            return {"ok": False, "error": str(e)}

    # public
    def get_depth(self, symbol: str) -> dict:
        path = f"{WALLEX_DEPTH_PATH}/{symbol}"
        url = f"{self.base}{path}"
        req = Request(url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return json.loads(resp.read())

    # private
    def place_order(self, side: str, symbol: str, price: float,
                    amount: float, order_type: str = "limit") -> OrderResult:
        path = WALLEX_ORDER_PATH
        payload = {"side": side, "symbol": symbol,
                   "type": order_type, "price": price, "amount": amount}
        resp = self._request("POST", path, payload)
        ok = resp.get("ok", False) if isinstance(resp, dict) else False
        return OrderResult(
            ok=ok, exchange="wallex", side=side, symbol=symbol,
            price=price, amount=amount,
            order_id=str(resp.get("id", "")) if ok else None,
            raw=resp,
            error=resp.get("message", resp.get("error", "")) if not ok else "",
        )

    def cancel_order(self, order_id: str) -> bool:
        path = f"{WALLEX_ORDER_PATH}/{order_id}/cancel"
        resp = self._request("POST", path, {})
        return resp.get("ok", False) if isinstance(resp, dict) else False

    def get_order(self, order_id: str) -> dict:
        path = f"{WALLEX_ORDER_PATH}/{order_id}"
        return self._request("GET", path)


# ── Nobitex ─────────────────────────────────────────────────────────────────

class NobitexClient:
    """Auth: Authorization: Token <api_key>"""

    def __init__(self) -> None:
        self.base = NOBITEX_BASE.rstrip("/")
        self.api_key = NOBITEX_API_KEY

    def _headers(self, with_auth: bool = False) -> dict:
        h: dict = {"Content-Type": "application/json",
                   "Accept": "application/json"}
        if with_auth and self.api_key:
            h["Authorization"] = f"Token {self.api_key}"
        return h

    def _request(self, method: str, path: str, payload: dict | None = None,
                 auth: bool = False) -> dict:
        body = json.dumps(payload, separators=(",", ":")) if payload else ""
        headers = self._headers(auth)
        if body:
            headers["Content-Length"] = str(len(body))

        url = f"{self.base}{path}"
        req = Request(url, data=body.encode() if body else None,
                      headers=headers, method=method)
        try:
            with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return json.loads(resp.read())
        except HTTPError as e:
            err = e.read().decode()[:400]
            log.error("Nobitex %s %s -> HTTP %s: %s", method, path, e.code, err)
            return {"ok": False, "error": f"HTTP {e.code}: {err}"}
        except Exception as e:
            log.error("Nobitex %s %s -> %s", method, path, e)
            return {"ok": False, "error": str(e)}

    # public
    def get_depth(self, symbol: str) -> dict:
        path = f"{NOBITEX_DEPTH_PATH}/{symbol}"
        return self._request("GET", path, auth=False)

    # private
    def place_order(self, side: str, symbol: str, price: float,
                    amount: float, order_type: str = "limit") -> OrderResult:
        path = NOBITEX_ORDER_PATH
        payload = {"type": order_type, "symbol": symbol,
                   "side": side, "price": price, "volume": amount}
        resp = self._request("POST", path, payload, auth=True)
        ok = resp.get("ok", False) if isinstance(resp, dict) else False
        return OrderResult(
            ok=ok, exchange="nobitex", side=side, symbol=symbol,
            price=price, amount=amount,
            order_id=str(resp.get("id", "")) if ok else None,
            raw=resp,
            error=resp.get("error", resp.get("message", "")) if not ok else "",
        )

    def cancel_order(self, order_id: str) -> bool:
        path = f"{NOBITEX_ORDER_PATH}/{order_id}/cancel"
        resp = self._request("POST", path, {}, auth=True)
        return resp.get("ok", False) if isinstance(resp, dict) else False

    def get_order(self, order_id: str) -> dict:
        path = f"{NOBITEX_ORDER_PATH}/{order_id}"
        return self._request("GET", path, auth=True)