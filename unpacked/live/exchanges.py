"""
Public order-book clients for Wallex and Nobitex.

Private order placement is intentionally blocked in this build. The uploaded
private endpoints/signatures and order lifecycle are not yet verified.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

from config import (
    WALLEX_API_KEY,
    WALLEX_SECRET,
    WALLEX_BASE,
    WALLEX_DEPTH_PATH,
    NOBITEX_API_KEY,
    NOBITEX_BASE,
    NOBITEX_DEPTH_PATH,
    HTTP_TIMEOUT,
)


# ── data types ──────────────────────────────────────────────────────────────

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


# ── Wallex client ───────────────────────────────────────────────────────────

class WallexClient:
    """
    Signing: X-Auth-Timestamp (ms), X-Auth-Signature = HMAC-SHA512(secret,
    method + path + timestamp + body_sha512)
    Headers: X-API-Key, X-Auth-Timestamp, X-Auth-Signature
    """

    def __init__(self) -> None:
        self.base = WALLEX_BASE.rstrip("/")
        self.api_key = WALLEX_API_KEY
        self.secret = WALLEX_SECRET

    def _sign(self, method: str, path: str, ts_ms: str, body_sha512: str) -> str:
        msg = f"{method}{path}{ts_ms}{body_sha512}".encode()
        return hmac.new(self.secret.encode(), msg, hashlib.sha512).hexdigest()

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        if method.upper() != "GET":
            raise RuntimeError("LIVE_LOCKED: private mutations are disabled pending API verification")
        body = ""
        if payload is not None:
            import json
            body = json.dumps(payload, separators=(",", ":"))
        ts_ms = str(int(time.time() * 1000))
        body_sha512 = hashlib.sha512(body.encode()).hexdigest()
        sig = self._sign(method, path, ts_ms, body_sha512)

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
                import json
                return json.loads(resp.read())
        except HTTPError as e:
            return {"ok": False, "error": f"HTTP {e.code}: {e.read().decode()[:300]}"}

    # ── public helpers ─────────────────────────────────────────────────────

    def get_markets(self) -> list[str]:
        """Return symbols from Wallex public spot market catalogue."""
        url = f"{self.base}/v1/markets"
        req = Request(url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            import json
            payload = json.loads(resp.read())
        result = payload.get("result", {}) if isinstance(payload, dict) else {}
        markets = result.get("symbols", {}) if isinstance(result, dict) else {}
        symbols = []
        if isinstance(markets, dict):
            rows = markets.values()
        elif isinstance(markets, list):
            rows = markets
        else:
            rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("symbol", "")).upper().replace("-", "").replace("_", "")
            status = str(row.get("status", "")).lower()
            if symbol and status not in ("closed", "disabled", "inactive"):
                if row.get("isClosed") is not True and row.get("active") is not False:
                    symbols.append(symbol)
        return sorted(set(symbols))

    def get_depth(self, symbol: str) -> dict:
        """GET /v1/depth?symbol=SYMBOL — official public endpoint, no auth."""
        # Official Wallex public order book: GET /v1/depth?symbol=BTCUSDT
        from urllib.parse import urlencode
        query = urlencode({"symbol": symbol})
        url = f"{self.base}{WALLEX_DEPTH_PATH}?{query}"
        req = Request(url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            import json
            return json.loads(resp.read())

    # ── private: place / cancel / status ──────────────────────────────────

    def place_order(self, side: str, symbol: str, price: float,
                    amount: float, order_type: str = "limit") -> OrderResult:
        """
        POST /v2/orders
        body: {side, symbol, type, price, amount}
        side: "buy" | "sell"
        """
        path = "/v2/orders"
        payload = {
            "side": side,
            "symbol": symbol,
            "type": order_type,
            "price": price,
            "amount": amount,
        }
        resp = self._request("POST", path, payload)
        ok = resp.get("ok", False) if isinstance(resp, dict) else False
        return OrderResult(
            ok=ok, exchange="wallex", side=side, symbol=symbol,
            price=price, amount=amount,
            order_id=str(resp.get("id", "")) if ok else None,
            raw=resp,
            error=resp.get("message", "") if not ok else "",
        )

    def cancel_order(self, order_id: str) -> bool:
        path = f"/v2/orders/{order_id}/cancel"
        resp = self._request("POST", path, {})
        return resp.get("ok", False) if isinstance(resp, dict) else False

    def get_order(self, order_id: str) -> dict:
        path = f"/v2/orders/{order_id}"
        return self._request("GET", path)


# ── Nobitex client ──────────────────────────────────────────────────────────

class NobitexClient:
    """
    Public order book: GET /v3/orderbook/SYMBOL (no authentication).
    Private trading endpoints are not enabled in this build.
    """

    def __init__(self) -> None:
        self.base = NOBITEX_BASE.rstrip("/")
        self.api_key = NOBITEX_API_KEY

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Token {self.api_key}"
        return h

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        if method.upper() != "GET":
            raise RuntimeError("LIVE_LOCKED: private mutations are disabled pending API verification")
        import json
        body = json.dumps(payload, separators=(",", ":")) if payload else ""
        headers = self._headers()
        if body:
            headers["Content-Length"] = str(len(body))
        url = f"{self.base}{path}"
        req = Request(url, data=body.encode() if body else None,
                      headers=headers, method=method)
        try:
            with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return json.loads(resp.read())
        except HTTPError as e:
            return {"ok": False, "error": f"HTTP {e.code}: {e.read().decode()[:300]}"}

    # ── public ────────────────────────────────────────────────────────────

    def get_markets(self) -> list[str]:
        """Return currently open Nobitex spot symbols from public market stats."""
        url = f"{self.base}/market/stats"
        req = Request(url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            import json
            payload = json.loads(resp.read())
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise RuntimeError("Nobitex market catalogue response was not successful")
        stats = payload.get("stats", {})
        symbols = []
        if isinstance(stats, dict):
            for market, details in stats.items():
                if isinstance(details, dict) and details.get("isClosed") is True:
                    continue
                symbol = str(market).upper().replace("-", "").replace("_", "")
                if symbol:
                    symbols.append(symbol)
        return sorted(set(symbols))

    def get_depth(self, symbol: str) -> dict:
        # Official Nobitex public order book: GET /v3/orderbook/SYMBOL
        path = f"{NOBITEX_DEPTH_PATH}/{symbol}"
        url = f"{self.base}{path}"
        req = Request(url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            import json
            return json.loads(resp.read())

    # ── private ───────────────────────────────────────────────────────────

    def place_order(self, side: str, symbol: str, price: float,
                    amount: float, order_type: str = "limit") -> OrderResult:
        """
        POST /v3/orders
        body: {type, symbol, side, price, volume}
        side: "buy" | "sell"
        volume: in base currency (e.g. BTC amount)
        """
        path = "/v3/orders"
        payload = {
            "type": order_type,
            "symbol": symbol,
            "side": side,
            "price": price,
            "volume": amount,
        }
        resp = self._request("POST", path, payload)
        ok = resp.get("ok", False) if isinstance(resp, dict) else False
        return OrderResult(
            ok=ok, exchange="nobitex", side=side, symbol=symbol,
            price=price, amount=amount,
            order_id=str(resp.get("id", "")) if ok else None,
            raw=resp,
            error=resp.get("error", resp.get("message", "")) if not ok else "",
        )

    def cancel_order(self, order_id: str) -> bool:
        path = f"/v3/orders/{order_id}/cancel"
        resp = self._request("POST", path, {})
        return resp.get("ok", False) if isinstance(resp, dict) else False

    def get_order(self, order_id: str) -> dict:
        path = f"/v3/orders/{order_id}"
        return self._request("GET", path)