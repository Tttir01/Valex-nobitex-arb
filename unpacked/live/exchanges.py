"""
Public order-book clients for Wallex and Nobitex.

Private order placement is intentionally blocked in this build. The uploaded
private endpoints/signatures and order lifecycle are not yet verified.
"""

from __future__ import annotations

import hashlib
import os
import hmac
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.request import Request, urlopen as _stdlib_urlopen, build_opener, ProxyHandler
from urllib.parse import urlsplit, unquote
from urllib.error import HTTPError
from urllib.parse import urlencode



def _exchange_proxy_config() -> dict | None:
    """Parse the authenticated HTTP CONNECT proxy used only for exchange APIs.

    EXCHANGE_HTTPS_PROXY must be an http://user:password@private-host:port URL.
    Keep this endpoint on a private WireGuard network; never expose an open proxy.
    """
    raw = os.getenv("EXCHANGE_HTTPS_PROXY", "").strip()
    if not raw:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "http" or not parsed.hostname or not parsed.port:
        raise RuntimeError("EXCHANGE_HTTPS_PROXY must be an authenticated http://user:password@host:port URL")
    username = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    if not username or not password:
        raise RuntimeError("EXCHANGE_HTTPS_PROXY requires both proxy username and password")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise RuntimeError("EXCHANGE_HTTPS_PROXY must not contain a path, query, or fragment")
    return {"host": parsed.hostname, "port": parsed.port, "auth": (username, password), "url": raw}


def urlopen(request, timeout=10):
    """Route exchange HTTP(S) requests through the optional private egress bridge."""
    proxy = _exchange_proxy_config()
    if proxy is None:
        return _stdlib_urlopen(request, timeout=timeout)
    opener = build_opener(ProxyHandler({"http": proxy["url"], "https": proxy["url"]}))
    return opener.open(request, timeout=timeout)

from config import (
    WALLEX_API_KEY,
    WALLEX_BASE,
    WALLEX_DEPTH_PATH,
    NOBITEX_API_KEY,
    NOBITEX_BASE,
    NOBITEX_DEPTH_PATH,
    HTTP_TIMEOUT,
    ENABLE_LIVE_TRADING,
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


def normalize_order_state(exchange: str, response: dict) -> dict:
    """Normalize documented exchange order fields without discarding partial fills.

    Unknown or malformed states remain non-terminal/unknown so callers must fail closed.
    """
    if not isinstance(response, dict):
        raise TypeError("order response must be a dictionary")
    venue = str(exchange).strip().lower()
    order = response
    if venue == "wallex" and isinstance(response.get("result"), dict):
        order = response["result"]
    elif venue == "nobitex" and isinstance(response.get("order"), dict):
        order = response["order"]
    elif venue not in ("wallex", "nobitex"):
        raise ValueError("exchange must be wallex or nobitex")

    def number(*keys: str) -> float | None:
        for key in keys:
            if key not in order or order.get(key) is None:
                continue
            try:
                value = float(order[key])
                if value >= 0 and value == value and value not in (float("inf"), float("-inf")):
                    return value
            except (TypeError, ValueError, OverflowError):
                return None
        return None

    if venue == "wallex":
        original = number("origQty", "quantity")
        filled = number("executedQty")
        remaining = max(0.0, original - filled) if original is not None and filled is not None else None
        raw_status = str(order.get("status", "")).strip().upper()
        if raw_status == "FILLED":
            status = "filled"
        elif raw_status == "CANCELED":
            status = "canceled"
        elif raw_status == "NEW":
            status = "partially_filled" if filled is not None and filled > 0 else "open"
        elif raw_status in ("PARTIALLY_FILLED", "PARTIAL"):
            status = "partially_filled"
        else:
            status = "unknown"
        avg_price = number("executedPrice")
        fee = number("fee")
    else:
        original = number("amount")
        filled = number("matchedAmount")
        remaining = number("unmatchedAmount")
        raw_status = str(order.get("status", "")).strip().lower()
        if raw_status in ("done", "filled"):
            status = "filled"
        elif raw_status in ("canceled", "cancelled"):
            status = "canceled"
        elif raw_status == "active":
            status = "partially_filled" if filled is not None and filled > 0 else "open"
        elif raw_status == "inactive":
            status = "inactive"
        else:
            status = "unknown"
        avg_price = number("averagePrice")
        fee = number("fee")

    # A cancellation can retain a non-zero matched amount; never erase that fill.
    if filled is not None and original is not None and filled > original + max(1e-12, original * 1e-9):
        status = "unknown"
    return {
        "exchange": venue,
        "status": status,
        "raw_status": raw_status,
        "original_quantity": original,
        "filled_quantity": filled,
        "remaining_quantity": remaining,
        "average_fill_price": avg_price,
        "fee": fee,
        "is_terminal": status in ("filled", "canceled"),
        "has_partial_fill": filled is not None and filled > 0 and (
            original is None or filled < original
        ),
        "raw": order,
    }


# ── Wallex client ───────────────────────────────────────────────────────────

class WallexClient:
    """
    Spot order API: POST /v1/account/orders.
    Authentication: X-API-Key. Private mutations stay disabled unless
    ENABLE_LIVE_TRADING=true is explicitly configured outside the scanner.
    """

    def __init__(self) -> None:
        self.base = WALLEX_BASE.rstrip("/")
        self.api_key = WALLEX_API_KEY
        self.api_key = WALLEX_API_KEY

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        method = method.upper()
        if method not in ("GET", "POST", "DELETE"):
            raise ValueError(f"Unsupported Wallex method: {method}")
        if method != "GET" and not ENABLE_LIVE_TRADING:
            raise RuntimeError("LIVE_LOCKED: ENABLE_LIVE_TRADING is false")
        if not self.api_key:
            raise RuntimeError("WALLEX_API_KEY is not configured")
        import json
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False) if payload is not None else ""
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-API-Key": self.api_key,
        }
        if body:
            headers["Content-Length"] = str(len(body))
        url = f"{self.base}{path}"
        req = Request(url, data=body.encode("utf-8") if body else None,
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

    def get_market_constraints(self, symbol: str) -> dict:
        """Read official public market limits from GET /v1/markets."""
        cache = getattr(self, "_market_constraints_cache", None)
        if cache is None:
            url = f"{self.base}/v1/markets"
            req = Request(url, headers={"Accept": "application/json"})
            with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                import json
                payload = json.loads(resp.read())
            if not isinstance(payload, dict) or payload.get("success") is not True:
                raise RuntimeError("Wallex market metadata response was not successful")
            result = payload.get("result") or {}
            symbols = result.get("symbols") or {}
            if not isinstance(symbols, dict):
                raise RuntimeError("Wallex market metadata has no symbols map")
            cache = {str(k).upper(): v for k, v in symbols.items() if isinstance(v, dict)}
            self._market_constraints_cache = cache
        row = cache.get(symbol.upper())
        if not isinstance(row, dict):
            raise RuntimeError(f"Wallex market constraints unavailable for {symbol}")
        try:
            minimum = float(row["minNotional"])
            min_qty = float(row["minQty"])
        except (KeyError, TypeError, ValueError):
            raise RuntimeError(f"Wallex minimum order fields missing for {symbol}")
        if minimum <= 0 or min_qty <= 0:
            raise RuntimeError(f"Wallex minimum order fields invalid for {symbol}")
        stats = row.get("stats") if isinstance(row.get("stats"), dict) else {}
        def optional_price(key: str) -> float | None:
            try:
                value = float(stats.get(key))
                return value if value > 0 else None
            except (TypeError, ValueError):
                return None
        return {"min_notional": minimum, "min_qty": min_qty,
                "quote_asset": str(row.get("quoteAsset", "")).upper(),
                "stats_bid": optional_price("bidPrice"),
                "stats_ask": optional_price("askPrice"),
                "stats_last": optional_price("lastPrice")}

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

    def get_all_depths(self) -> dict[str, dict]:
        """Fetch all public Wallex order books in one request (GET /v2/depth/all)."""
        import json
        url = f"{self.base}/v2/depth/all"
        req = Request(url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            payload = json.loads(resp.read())
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise RuntimeError("Wallex bulk orderbook response was not successful")
        result = payload.get("result")
        if not isinstance(result, dict):
            raise RuntimeError("Wallex bulk orderbook response has no result map")
        books = {}
        for raw_symbol, book in result.items():
            symbol = str(raw_symbol).upper().replace("-", "").replace("_", "")
            if symbol and isinstance(book, dict):
                books[symbol] = book
        if not books:
            raise RuntimeError("Wallex bulk orderbook response contained no books")
        return books

    def get_latest_trade_timestamp(self, symbol: str) -> float:
        """Return the newest public trade timestamp for a symbol as Unix seconds."""
        from datetime import datetime, timezone
        query = urlencode({"symbol": symbol})
        url = f"{self.base}/v1/trades?{query}"
        req = Request(url, headers={"Accept": "application/json"})
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            import json
            payload = json.loads(resp.read())
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise RuntimeError("Wallex recent-trades response was not successful")
        result = payload.get("result") or {}
        trades = result.get("latestTrades") if isinstance(result, dict) else None
        if not isinstance(trades, list) or not trades:
            raise RuntimeError(f"Wallex recent-trades list is empty for {symbol}")
        stamps = []
        for trade in trades:
            raw = trade.get("timestamp") if isinstance(trade, dict) else None
            if raw is None or isinstance(raw, bool):
                continue
            # Wallex responses may encode trade timestamps as ISO-8601 strings,
            # Unix seconds, or Unix milliseconds. Normalize all to Unix seconds.
            if isinstance(raw, (int, float)):
                stamp = float(raw)
                if stamp > 10_000_000_000:
                    stamp /= 1000.0
                if stamp > 0 and stamp == stamp and stamp not in (float("inf"), float("-inf")):
                    stamps.append(stamp)
                continue
            if not isinstance(raw, str) or not raw.strip():
                continue
            text = raw.strip()
            try:
                stamp = float(text)
                if stamp > 10_000_000_000:
                    stamp /= 1000.0
                if stamp > 0 and stamp == stamp and stamp not in (float("inf"), float("-inf")):
                    stamps.append(stamp)
                continue
            except ValueError:
                pass
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                stamps.append(parsed.timestamp())
            except ValueError:
                continue
        if not stamps:
            raise RuntimeError(f"Wallex recent-trades timestamps are invalid for {symbol}")
        return max(stamps)

    def get_live_depth(self, symbol: str, timeout: float = 8.0) -> dict:
        """Read a fresh two-sided order-book snapshot from Wallex public WebSocket.

        Wallex's public streamer uses the raw WebSocket endpoint /ws and sends
        JSON array events [channel, levels]. Both sides must arrive before return.
        """
        import json
        import threading
        import websocket

        symbol = str(symbol).upper().strip()
        if not symbol or timeout <= 0:
            raise ValueError("symbol and positive timeout are required")

        received: dict[str, list] = {}
        failure: list[str] = []
        ready = threading.Event()

        def normalize_levels(data: object) -> list:
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                try:
                    return [value for _, value in sorted(
                        data.items(), key=lambda item: int(item[0])
                    )]
                except (TypeError, ValueError):
                    return list(data.values())
            return []

        def on_open(ws) -> None:
            ws.send(json.dumps(["subscribe", {"channel": f"{symbol}@buyDepth"}]))
            ws.send(json.dumps(["subscribe", {"channel": f"{symbol}@sellDepth"}]))

        def on_message(ws, message: str) -> None:
            try:
                payload = json.loads(message)
                if not isinstance(payload, list) or len(payload) < 2:
                    return
                channel = str(payload[0]).upper()
                values = normalize_levels(payload[1])
                if not values:
                    return
                if channel == f"{symbol}@BUYDEPTH":
                    received["bids"] = values
                elif channel == f"{symbol}@SELLDEPTH":
                    received["asks"] = values
                if received.get("bids") and received.get("asks"):
                    ready.set()
            except (TypeError, ValueError):
                return

        def on_error(ws, error) -> None:
            failure.append(f"{type(error).__name__}: {str(error)[:200]}")
            ready.set()

        app = websocket.WebSocketApp(
            "wss://api.wallex.ir/ws",
            on_open=on_open,
            on_message=on_message,
            on_error=on_error,
        )
        proxy = _exchange_proxy_config()
        websocket_kwargs = {"ping_interval": 20, "ping_timeout": 10}
        if proxy:
            websocket_kwargs.update({
                "http_proxy_host": proxy["host"],
                "http_proxy_port": proxy["port"],
                "http_proxy_auth": proxy["auth"],
                "proxy_type": "http",
            })
        worker = threading.Thread(
            target=app.run_forever,
            kwargs=websocket_kwargs,
            daemon=True,
        )
        worker.start()
        try:
            if not ready.wait(timeout):
                raise RuntimeError(f"Wallex live depth snapshot timed out for {symbol}")
            if failure:
                raise RuntimeError(f"Wallex WebSocket unavailable: {failure[-1]}")
            if not received.get("bids") or not received.get("asks"):
                raise RuntimeError(f"Wallex live depth was incomplete for {symbol}")
            return {
                "bids": received["bids"],
                "asks": received["asks"],
                "_received_at": time.time(),
                "_source": "wallex_websocket_depth",
            }
        finally:
            app.close()
            worker.join(timeout=1.0)

    # ── private: place / cancel / status ──────────────────────────────────

    def place_order(self, side: str, symbol: str, price: float,
                    amount: float, order_type: str = "limit",
                    client_order_id: str | None = None) -> OrderResult:
        """
        POST /v1/account/orders
        Limit order fields: symbol, type=LIMIT, side=BUY|SELL, price, quantity.
        """
        if side.lower() not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        if order_type.lower() != "limit":
            raise ValueError("Only LIMIT orders are supported by this adapter")
        if price <= 0 or amount <= 0:
            raise ValueError("price and amount must be positive")
        path = "/v1/account/orders"
        payload = {
            "symbol": symbol.upper(),
            "type": "LIMIT",
            "side": side.upper(),
            "price": str(price),
            "quantity": str(amount),
        }
        if client_order_id is not None:
            client_order_id = str(client_order_id).strip()
            if not client_order_id:
                raise ValueError("client_order_id must not be empty")
            # Wallex documents client_id on create and clientOrderId in responses.
            payload["client_id"] = client_order_id
        resp = self._request("POST", path, payload)
        result = resp.get("result", {}) if isinstance(resp, dict) else {}
        ok = resp.get("success") is True and isinstance(result, dict)
        return OrderResult(
            ok=ok, exchange="wallex", side=side, symbol=symbol,
            price=price, amount=amount,
            order_id=str(result.get("clientOrderId", "")) if ok else None,
            raw=resp,
            error=resp.get("message", resp.get("error", "")) if not ok else "",
        )

    def cancel_order(self, order_id: str) -> bool:
        from urllib.parse import urlencode
        path = "/v1/account/orders?" + urlencode({"clientOrderId": order_id})
        resp = self._request("DELETE", path)
        return resp.get("success") is True if isinstance(resp, dict) else False

    def get_order(self, order_id: str) -> dict:
        from urllib.parse import quote
        path = "/v1/account/orders/" + quote(str(order_id), safe="")
        return self._request("GET", path)

    def order_status(self, client_order_id: str) -> dict:
        """Read one Wallex order by its clientOrderId for recovery reconciliation."""
        identifier = str(client_order_id).strip()
        if not identifier:
            raise ValueError("client_order_id must not be empty")
        return self.get_order(identifier)


# ── Bitpin public rate fallback (read-only; not used for arbitrage markets) ──

class BitpinPublicClient:
    """Read-only USDT/IRT ticker used only when Nobitex conversion is unavailable.

    Bitpin documents IRT as Toman. A market-data timestamp is mandatory; HTTP
    response time is deliberately not treated as quote freshness.
    """

    BASE = "https://api.bitpin.org"
    MAX_AGE_SECONDS = 180

    def get_usdt_toman_rate(self) -> float:
        from datetime import datetime, timezone

        url = f"{self.BASE}/api/v1/mkt/tickers/"
        req = Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "WallexNobitexArbitrageMonitor/1.0 (public-rate-fallback)",
        })
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            import json
            payload = json.loads(resp.read())

        rows = payload.get("results", []) if isinstance(payload, dict) else []
        item = next((row for row in rows if isinstance(row, dict)
                     and str(row.get("code", "")).upper() == "USDT_IRT"), None)
        if not isinstance(item, dict):
            raise RuntimeError("Bitpin USDT_IRT ticker is unavailable")

        raw_price = item.get("price") or item.get("last_price")
        try:
            price = float(raw_price)
        except (TypeError, ValueError, OverflowError):
            raise RuntimeError("Bitpin USDT_IRT ticker price is invalid")
        # Guard against wrong quote units or malformed API payloads.
        if not 1_000 <= price <= 10_000_000:
            raise RuntimeError("Bitpin USDT_IRT price is outside the valid Toman range")

        info = item.get("price_info") or {}
        book_info = item.get("order_book_info") or {}
        raw_stamp = (
            info.get("created_at") if isinstance(info, dict) else None
        ) or (
            book_info.get("created_at") if isinstance(book_info, dict) else None
        ) or (
            book_info.get("time") if isinstance(book_info, dict) else None
        ) or item.get("updated_at") or item.get("timestamp")

        try:
            if isinstance(raw_stamp, str) and not raw_stamp.replace(".", "", 1).isdigit():
                stamp = datetime.fromisoformat(raw_stamp.replace("Z", "+00:00")).timestamp()
            else:
                stamp = float(raw_stamp)
                if stamp > 10_000_000_000:
                    stamp /= 1000.0
            age = datetime.now(timezone.utc).timestamp() - stamp
            if age < -30 or age > self.MAX_AGE_SECONDS:
                raise RuntimeError("Bitpin USDT_IRT ticker is stale")
        except (TypeError, ValueError, OverflowError):
            raise RuntimeError("Bitpin USDT_IRT ticker has no valid market timestamp")

        return price


# ── Nobitex client ──────────────────────────────────────────────────────────

class NobitexClient:
    """
    Public order book: GET /v3/orderbook/SYMBOL (no authentication).
    Spot orders use the documented legacy API token header.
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
        method = method.upper()
        allowed = {
            ("POST", "/market/orders/add"),
            ("POST", "/market/orders/update-status"),
            ("POST", "/market/orders/status"),
            ("GET", "/market/orders/list"),
        }
        if (method, path) not in allowed and method != "GET":
            raise RuntimeError("Nobitex endpoint is not allow-listed")
        is_mutation = (method, path) in {
            ("POST", "/market/orders/add"),
            ("POST", "/market/orders/update-status"),
        }
        if is_mutation and not ENABLE_LIVE_TRADING:
            raise RuntimeError("LIVE_LOCKED: ENABLE_LIVE_TRADING is false")
        if not self.api_key:
            raise RuntimeError("NOBITEX_API_KEY is not configured")
        import json
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False) if payload is not None else ""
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
                raw_symbol = str(market).upper().replace("_", "")
                # Nobitex stats keys use BASE-RLS; the matching Wallex quote is TMN.
                # Both represent the same market, but Nobitex order-book prices are Rials.
                if raw_symbol.endswith("-RLS"):
                    symbol = raw_symbol[:-4].replace("-", "") + "TMN"
                else:
                    symbol = raw_symbol.replace("-", "")
                if symbol and symbol not in ("GLOBAL",):
                    symbols.append(symbol)
        return sorted(set(symbols))

    def get_market_constraints(self, symbol: str) -> dict:
        """Read public Nobitex /v2/options min-order limits (no API key)."""
        options = getattr(self, "_public_options_cache", None)
        if options is None:
            # Public market metadata is shared by every symbol. Retry transient
            # network timeouts before failing closed for the current scan cycle.
            url = f"{self.base}/v2/options"
            req = Request(url, headers={"Accept": "application/json"})
            last_error = None
            for attempt in range(3):
                try:
                    with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                        import json
                        options = json.loads(resp.read())
                    last_error = None
                    break
                except (TimeoutError, OSError) as exc:
                    last_error = exc
                    if attempt < 2:
                        time.sleep(0.5 * (attempt + 1))
            if last_error is not None:
                raise RuntimeError(
                    f"Nobitex /v2/options unavailable after 3 attempts: "
                    f"{type(last_error).__name__}"
                ) from last_error
            if not isinstance(options, dict) or options.get("status") != "ok":
                raise RuntimeError("Nobitex /v2/options response was not successful")
            self._public_options_cache = options
        normalized = symbol.upper().replace("-", "").replace("_", "")
        quote = "usdt" if normalized.endswith("USDT") else "rls" if normalized.endswith("TMN") else None
        if quote is None:
            raise RuntimeError(f"Unsupported quote currency for minimum order: {symbol}")
        min_orders = (options.get("nobitex") or {}).get("minOrders") or {}
        raw_minimum = min_orders.get(quote)
        try:
            minimum = float(raw_minimum)
        except (TypeError, ValueError):
            raise RuntimeError(f"Nobitex minimum order is unknown for {quote}")
        if quote == "rls":
            minimum /= 10.0  # Nobitex API amounts are Rial; scanner uses Toman.
        if minimum <= 0:
            raise RuntimeError(f"Nobitex minimum order is invalid for {quote}")
        return {"min_notional": minimum, "quote_asset": "USDT" if quote == "usdt" else "TOMAN"}

    def get_withdrawal_networks(self, asset: str) -> list[dict]:
        """Read current Nobitex withdrawal networks/fees from public /v2/options."""
        options = getattr(self, "_public_options_cache", None)
        if options is None:
            # Populate and validate the same public metadata cache.
            self.get_market_constraints("BTCUSDT")
            options = self._public_options_cache
        code = str(asset).strip().lower()
        coins = options.get("coins") or []
        coin = next((x for x in coins if isinstance(x, dict) and str(x.get("coin", "")).lower() == code), None)
        if not isinstance(coin, dict):
            return []
        networks = coin.get("networkList", coin.get("network_list", {})) or {}
        if not isinstance(networks, dict):
            return []
        result = []
        for key, value in networks.items():
            if not isinstance(value, dict):
                continue
            fee = value.get("withdrawFee", value.get("withdraw_fee"))
            minimum = value.get("withdrawMin", value.get("withdraw_min"))
            try:
                fee = float(fee) if fee is not None else None
                minimum = float(minimum) if minimum is not None else None
            except (TypeError, ValueError):
                fee = minimum = None
            result.append({"network": str(value.get("network") or key),
                           "withdraw_enabled": value.get("withdrawEnable", value.get("withdraw_enable")) is True,
                           "deposit_enabled": value.get("depositEnable", value.get("deposit_enable")) is True,
                           "withdraw_fee": fee, "withdraw_min": minimum})
        return result

    def get_all_depths(self) -> dict[str, dict]:
        """Fetch all public Nobitex order books in one request (GET /v3/orderbook/all).

        Nobitex uses IRT tickers and Rial prices for fiat books. Keys are mapped
        to the scanner's shared TMN labels; price conversion remains in cycle.py.
        """
        import json
        url = f"{self.base}/v3/orderbook/all"
        req = Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "WallexNobitexArbitrageMonitor/1.0 (public-market-data; contact: repository-owner)",
        })
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            payload = json.loads(resp.read())
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise RuntimeError("Nobitex bulk orderbook response was not successful")
        books = {}
        # The bulk endpoint publishes one shared lastUpdate at the response
        # root; individual market objects may omit it. Propagate that
        # timestamp so the scanner can apply the same freshness gate per book.
        bulk_last_update = payload.get("lastUpdate")
        for raw_symbol, book in payload.items():
            if raw_symbol in ("status", "lastUpdate", "lastTradePrice") or not isinstance(book, dict):
                continue
            symbol = str(raw_symbol).upper().replace("-", "").replace("_", "")
            if symbol.endswith("IRT"):
                symbol = symbol[:-3] + "TMN"
            if symbol and isinstance(book.get("bids"), list) and isinstance(book.get("asks"), list):
                normalized_book = dict(book)
                if normalized_book.get("lastUpdate") is None and bulk_last_update is not None:
                    normalized_book["lastUpdate"] = bulk_last_update
                books[symbol] = normalized_book
        if not books:
            raise RuntimeError("Nobitex bulk orderbook response contained no books")
        return books

    def get_depth(self, symbol: str) -> dict:
        # Official Nobitex public order book: GET /v3/orderbook/SYMBOL.
        # The shared scanner label BASETMN maps to Nobitex's BASEIRT ticker.
        normalized = symbol.upper().replace("-", "").replace("_", "")
        api_symbol = normalized[:-3] + "IRT" if normalized.endswith("TMN") else normalized
        path = f"{NOBITEX_DEPTH_PATH}/{api_symbol}"
        url = f"{self.base}{path}"
        req = Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "WallexNobitexArbitrageMonitor/1.0 (public-market-data; contact: repository-owner)",
        })
        try:
            with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                import json
                return json.loads(resp.read())
        except HTTPError as exc:
            # Preserve only non-sensitive edge diagnostics; never log request headers/tokens.
            try:
                body = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                body = ""
            headers = exc.headers or {}
            safe_headers = {
                key: headers.get(key)
                for key in ("Server", "CF-Ray", "Content-Type", "Retry-After")
                if headers.get(key) is not None
            }
            detail = f"Nobitex public orderbook HTTP {exc.code}; response_headers={safe_headers}; body={body!r}"
            raise RuntimeError(detail) from exc

    def get_usdt_toman_rate(self) -> float:
        """Return a fresh USDT/IRT mid-price in toman; use documented bulk book as fallback."""
        from datetime import datetime, timezone
        from urllib.error import HTTPError

        try:
            payload = self.get_depth("USDTIRT")
            book = payload
        except RuntimeError as exc:
            # get_depth wraps HTTPError with safe response diagnostics. Match only
            # the explicitly permitted endpoint/path errors before trying bulk.
            detail = str(exc)
            if not any(f"HTTP {code}" in detail for code in (403, 404, 405)):
                raise
            single_error = detail
            # Nobitex documents /v3/orderbook/all; some egress routes reject
            # individual market paths while allowing the bulk public endpoint.
            try:
                payload = self.get_depth("all")
            except RuntimeError as bulk_exc:
                raise RuntimeError(
                    f"USDTIRT single-market request failed ({single_error}); "
                    f"bulk orderbook fallback failed ({bulk_exc})"
                ) from bulk_exc
            book = payload.get("USDTIRT") if isinstance(payload, dict) else None

        if not isinstance(book, dict) or book.get("status", "ok") != "ok":
            raise RuntimeError("Nobitex USDTIRT order book is unavailable")
        updated = book.get("lastUpdate")
        try:
            stamp = float(updated)
            if stamp > 10_000_000_000:
                stamp /= 1000.0
            age = datetime.now(timezone.utc).timestamp() - stamp
            if age < -30 or age > 180:
                raise RuntimeError("Nobitex USDTIRT order book is stale")
        except (TypeError, ValueError):
            raise RuntimeError("Nobitex USDTIRT order book has no valid update time")
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        try:
            best_bid = max(float(level[0]) for level in bids if len(level) >= 2 and float(level[0]) > 0)
            best_ask = min(float(level[0]) for level in asks if len(level) >= 2 and float(level[0]) > 0)
        except (TypeError, ValueError, IndexError):
            raise RuntimeError("Nobitex USDTIRT order book has invalid bid/ask levels")
        if best_bid <= 0 or best_ask <= 0 or best_ask < best_bid:
            raise RuntimeError("Nobitex USDTIRT order book prices are invalid")
        return ((best_bid + best_ask) / 2.0) / 10.0

    # ── private ───────────────────────────────────────────────────────────

    def place_order(self, side: str, symbol: str, price: float,
                    amount: float, order_type: str = "limit",
                    client_order_id: str | None = None) -> OrderResult:
        """
        POST /market/orders/add
        Symbols are split into srcCurrency and dstCurrency (e.g. BTCUSDT).
        """
        if side.lower() not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        if order_type.lower() != "limit":
            raise ValueError("Only limit orders are supported by this adapter")
        if price <= 0 or amount <= 0:
            raise ValueError("price and amount must be positive")
        src, dst = self._split_symbol(symbol)
        payload = {
            "type": side.lower(),
            "execution": "limit",
            "srcCurrency": src,
            "dstCurrency": dst,
            "amount": str(amount),
            "price": str(price),
        }
        if client_order_id is not None:
            client_order_id = str(client_order_id).strip()
            if not client_order_id or len(client_order_id) > 32:
                raise ValueError("Nobitex client_order_id must contain 1 to 32 characters")
            # Official Nobitex API supports clientOrderId on create/status/cancel.
            payload["clientOrderId"] = client_order_id
        resp = self._request("POST", "/market/orders/add", payload)
        order = resp.get("order", {}) if isinstance(resp, dict) else {}
        ok = resp.get("status") == "ok" and isinstance(order, dict) and bool(order.get("id"))
        return OrderResult(
            ok=ok, exchange="nobitex", side=side, symbol=symbol,
            price=price, amount=amount,
            order_id=str(order.get("id")) if ok else None,
            raw=resp,
            error=resp.get("message", resp.get("code", "")) if not ok else "",
        )

    @staticmethod
    def _split_symbol(symbol: str) -> tuple[str, str]:
        normalized = symbol.upper().replace("-", "").replace("_", "")
        for quote in ("USDT", "RLS", "IRT", "TMN"):
            if normalized.endswith(quote) and len(normalized) > len(quote):
                # Nobitex fiat market API currency code is RLS (rial);
                # TMN/IRT are scanner-facing ticker aliases for that same market.
                dst = "usdt" if quote == "USDT" else "rls"
                return normalized[:-len(quote)].lower(), dst
        raise ValueError(f"Unsupported Nobitex quote asset in symbol: {symbol}")

    def cancel_order(self, order_id: str) -> bool:
        identifier = str(order_id).strip()
        if not identifier:
            raise ValueError("order_id must not be empty")
        lookup = {"order": int(identifier)} if identifier.isdigit() else {"clientOrderId": identifier}
        resp = self._request("POST", "/market/orders/update-status",
                             {**lookup, "status": "canceled"})
        return resp.get("status") == "ok" if isinstance(resp, dict) else False

    def get_order(self, order_id: str) -> dict:
        identifier = str(order_id).strip()
        if not identifier:
            raise ValueError("order_id must not be empty")
        lookup = {"id": int(identifier)} if identifier.isdigit() else {"clientOrderId": identifier}
        resp = self._request("POST", "/market/orders/status", lookup)
        if not isinstance(resp, dict) or resp.get("status") != "ok":
            return resp if isinstance(resp, dict) else {"status": "failed"}
        return resp.get("order", {})

    def order_status(self, order_id: int | str | None = None,
                     client_order_id: str | None = None) -> dict:
        """Read one Nobitex order using its known numeric ID or client order ID."""
        if (order_id is None) == (client_order_id is None):
            raise ValueError("provide exactly one of order_id or client_order_id")
        identifier = str(order_id if order_id is not None else client_order_id).strip()
        if not identifier:
            raise ValueError("order identifier must not be empty")
        return self.get_order(identifier)