"""
Public order-book clients for Wallex and Nobitex.

Private order placement is intentionally blocked in this build. The uploaded
private endpoints/signatures and order lifecycle are not yet verified.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import time
from decimal import Decimal
from dataclasses import dataclass, field
from typing import Optional
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

from config import (
    WALLEX_API_KEY,
    WALLEX_BASE,
    WALLEX_DEPTH_PATH,
    NOBITEX_API_KEY,
    NOBITEX_SPOT_TOKEN,
    NOBITEX_BASE,
    NOBITEX_DEPTH_PATH,
    HTTP_TIMEOUT,
    ENABLE_LIVE_TRADING,
)


def wallex_bulk_snapshot_is_eligible(meta: dict | None,
                                     max_age_seconds: float = 180.0) -> tuple[bool, str]:
    """Require an uncached, successful Wallex bulk snapshot with bounded HTTP age.

    This is a transport/cache freshness gate, not an exchange-side book timestamp.
    """
    if not isinstance(meta, dict):
        return False, "snapshot_metadata_missing"
    if meta.get("response_status") != 200:
        return False, "http_status_not_200"
    cache_status = str(meta.get("cache_status") or "").strip().upper()
    if cache_status != "MISS":
        return False, f"cache_status_{cache_status or 'UNKNOWN'}"
    try:
        upper = float(meta.get("response_age_upper_bound_seconds"))
        elapsed = float(meta.get("request_elapsed_seconds"))
    except (TypeError, ValueError, OverflowError):
        return False, "http_age_metadata_missing"
    if not math.isfinite(upper) or not math.isfinite(elapsed) or upper < 0 or elapsed < 0:
        return False, "http_age_metadata_invalid"
    if upper + elapsed > float(max_age_seconds):
        return False, f"http_snapshot_age_over_{max_age_seconds:g}s"
    return True, "eligible_http_snapshot"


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
        elif raw_status in ("active", "new", "inactive"):
            # New and Inactive are documented non-terminal states too. They
            # must remain unresolved rather than being mistaken for rejection.
            status = "partially_filled" if filled is not None and filled > 0 else "open"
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


def _validate_limit_order(side: str, symbol: str, price: float, amount: float) -> None:
    """Validate order inputs before constructing any private API request."""
    if not isinstance(side, str) or side.lower() not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    if not isinstance(symbol, str) or not symbol.strip() or any(ch.isspace() for ch in symbol):
        raise ValueError("symbol must be a non-empty market code without whitespace")
    for name, value in (("price", price), ("amount", amount)):
        try:
            numeric = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} must be a finite positive number") from exc
        if not math.isfinite(numeric) or numeric <= 0:
            raise ValueError(f"{name} must be a finite positive number")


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
        stats_invalid_fields = []
        def bounded_raw(key: str) -> str:
            raw = stats.get(key)
            # repr() escapes control characters; cap output so malformed public
            # metadata cannot inject multiline logs or create oversized records.
            return repr(raw)[:64] if key in stats else "<missing>"
        def optional_price(key: str) -> float | None:
            raw = stats.get(key)
            if raw is None:
                return None
            try:
                value = float(raw)
                # Preserve malformed reference values as an explicit failure
                # signal; do not confuse them with genuinely absent stats.
                if math.isfinite(value) and value > 0:
                    return value
            except (TypeError, ValueError, OverflowError):
                pass
            stats_invalid_fields.append(key)
            return None
        return {"min_notional": minimum, "min_qty": min_qty,
                "quote_asset": str(row.get("quoteAsset", "")).upper(),
                "stats_bid": optional_price("bidPrice"),
                "stats_ask": optional_price("askPrice"),
                "stats_last": optional_price("lastPrice"),
                "stats_bid_raw": bounded_raw("bidPrice"),
                "stats_ask_raw": bounded_raw("askPrice"),
                "stats_last_raw": bounded_raw("lastPrice"),
                "stats_invalid": bool(stats_invalid_fields),
                "stats_invalid_fields": tuple(stats_invalid_fields)}

    def get_depth(self, symbol: str) -> dict:
        """GET /v1/depth?symbol=SYMBOL — official public endpoint, no auth."""
        # Keep only a safe, bounded diagnostic snapshot; never retain request
        # headers, credentials, or the raw exchange response.
        from urllib.parse import urlencode
        query = urlencode({"symbol": symbol})
        url = f"{self.base}{WALLEX_DEPTH_PATH}?{query}"
        req = Request(url, headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache, max-age=0",
            "Pragma": "no-cache",
        })
        started = time.monotonic()
        self.last_single_depth_meta = {"symbol": str(symbol), "response_status": None,
                                       "cache_status": None, "elapsed_seconds": None,
                                       "error_type": None}
        try:
            with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                import json
                headers = getattr(resp, "headers", None)
                if headers is None:
                    info = getattr(resp, "info", None)
                    headers = info() if callable(info) else {}
                status = getattr(resp, "status", None)
                if status is None:
                    getcode = getattr(resp, "getcode", None)
                    status = getcode() if callable(getcode) else None
                cache_status = str(headers.get("X-Cache-Status") or "").strip().upper() or None
                self.last_single_depth_meta.update({
                    "response_status": status,
                    "cache_status": cache_status,
                })
                raw = resp.read()
                self.last_single_depth_meta["elapsed_seconds"] = round(
                    max(0.0, time.monotonic() - started), 4
                )
                if cache_status == "HIT":
                    raise RuntimeError(
                        "Wallex single-orderbook response was served from cache; freshness cannot be verified"
                    )
                payload = json.loads(raw)
                result = payload.get("result", payload.get("data", {})) if isinstance(payload, dict) else {}
                book = result if isinstance(result, dict) else {}
                bids = book.get("bid", book.get("bids", [])) or []
                asks = book.get("ask", book.get("asks", [])) or []
                self.last_single_depth_meta.update({
                    "bid_count": len(bids) if isinstance(bids, (list, dict)) else 0,
                    "ask_count": len(asks) if isinstance(asks, (list, dict)) else 0,
                })
                return payload
        except HTTPError as exc:
            headers = exc.headers or {}
            self.last_single_depth_meta.update({
                "response_status": exc.code,
                "cache_status": str(headers.get("X-Cache-Status") or "").strip().upper() or None,
                "elapsed_seconds": round(max(0.0, time.monotonic() - started), 4),
                "error_type": "HTTPError",
            })
            raise
        except Exception as exc:
            self.last_single_depth_meta.update({
                "elapsed_seconds": round(max(0.0, time.monotonic() - started), 4),
                "error_type": type(exc).__name__,
            })
            raise

    def get_all_depths(self) -> dict[str, dict]:
        """Fetch Wallex bulk books and retain HTTP cache/freshness evidence.

        The endpoint does not expose an exchange-side book timestamp. HTTP
        Date/cache headers are diagnostics for the whole response only; they
        are not per-symbol exchange timestamps and do not bypass trade-age
        safeguards.
        """
        import json
        from datetime import timezone
        from email.utils import parsedate_to_datetime

        url = f"{self.base}/v2/depth/all"
        request_started_at = time.time()
        request_started_mono = time.monotonic()
        req = Request(url, headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache, max-age=0",
            "Pragma": "no-cache",
        })
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            headers_received_at = time.time()
            headers = getattr(resp, "headers", None)
            if headers is None:
                info = getattr(resp, "info", None)
                headers = info() if callable(info) else {}
            response_status = getattr(resp, "status", None)
            if response_status is None:
                getcode = getattr(resp, "getcode", None)
                response_status = getcode() if callable(getcode) else None
            raw_body = resp.read()
            body_received_at = time.time()
        request_elapsed_seconds = max(0.0, time.monotonic() - request_started_mono)

        date_raw = headers.get("Date")
        date_epoch = None
        if date_raw:
            try:
                parsed_date = parsedate_to_datetime(date_raw)
                if parsed_date.tzinfo is None:
                    parsed_date = parsed_date.replace(tzinfo=timezone.utc)
                date_epoch = parsed_date.timestamp()
            except (TypeError, ValueError, OverflowError):
                date_epoch = None
        age_raw = headers.get("Age")
        try:
            age_header_seconds = max(0.0, float(age_raw)) if age_raw is not None else None
        except (TypeError, ValueError, OverflowError):
            age_header_seconds = None

        # HTTP Date is normally rounded to whole seconds. Preserve the signed
        # delta and a one-second uncertainty interval instead of hiding clock
        # skew by clamping every negative/positive value into an "age".
        date_delta_seconds = (
            headers_received_at - date_epoch if date_epoch is not None else None
        )
        response_age_lower_bound_seconds = None
        response_age_upper_bound_seconds = None
        if date_delta_seconds is not None and date_delta_seconds >= 0:
            response_age_lower_bound_seconds = date_delta_seconds + (age_header_seconds or 0.0)
            response_age_upper_bound_seconds = response_age_lower_bound_seconds + 1.0

        self.last_depth_snapshot_meta = {
            "request_started_at": request_started_at,
            "headers_received_at": headers_received_at,
            "body_received_at": body_received_at,
            "request_elapsed_seconds": request_elapsed_seconds,
            "response_status": response_status,
            "date_header": date_raw,
            "date_epoch": date_epoch,
            "date_delta_seconds": date_delta_seconds,
            "age_header_seconds": age_header_seconds,
            "response_age_lower_bound_seconds": response_age_lower_bound_seconds,
            "response_age_upper_bound_seconds": response_age_upper_bound_seconds,
            "cache_control": headers.get("Cache-Control"),
            "cache_status": headers.get("X-Cache-Status"),
            "server": headers.get("Server"),
            "request_cache_bypass": True,
            "exchange_timestamp": None,
        }

        payload = json.loads(raw_body)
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
        self.last_depth_snapshot_meta["books_count"] = len(books)
        return books

    def get_latest_trade_timestamp(self, symbol: str) -> float:
        """Return newest symbol-filtered public trade time as Unix seconds.

        Wallex may omit the symbol field from individual latestTrades records;
        when present, the field is checked against the requested market.
        """
        from datetime import datetime, timezone
        query = urlencode({"symbol": symbol})
        url = f"{self.base}/v1/trades?{query}"
        req = Request(url, headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache, max-age=0",
            "Pragma": "no-cache",
        })
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            import json
            headers = getattr(resp, "headers", None)
            if headers is None:
                info = getattr(resp, "info", None)
                headers = info() if callable(info) else {}
            cache_status = str(headers.get("X-Cache-Status") or "").strip().upper()
            if cache_status == "HIT":
                raise RuntimeError("Wallex recent-trades response was served from cache; freshness cannot be verified")
            payload = json.loads(resp.read())
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise RuntimeError("Wallex recent-trades response was not successful")
        result = payload.get("result") or {}
        trades = result.get("latestTrades") if isinstance(result, dict) else None
        if not isinstance(trades, list) or not trades:
            raise RuntimeError(f"Wallex recent-trades list is empty for {symbol}")
        expected_symbol = str(symbol).strip().upper().replace("-", "").replace("_", "")
        stamps = []
        for trade in trades:
            if not isinstance(trade, dict):
                continue
            # The public endpoint is symbol-filtered, but independently verify
            # each returned record so a malformed/mixed response cannot make a
            # different market appear fresh.
            returned_symbol = str(trade.get("symbol") or "").strip().upper().replace("-", "").replace("_", "")
            # Wallex may omit symbol in the symbol-filtered latestTrades
            # payload; validate it when present, but do not reject the
            # documented response shape solely for an omitted field.
            if returned_symbol and returned_symbol != expected_symbol:
                continue
            raw = trade.get("timestamp")
            if not isinstance(raw, str) or not raw.strip():
                continue
            try:
                parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                stamp = parsed.timestamp()
                if math.isfinite(stamp) and stamp > 0:
                    stamps.append(stamp)
            except (ValueError, OverflowError):
                continue
        if not stamps:
            raise RuntimeError(f"Wallex recent-trades timestamps are invalid or symbol-mismatched for {symbol}")
        return max(stamps)

    # ── private: place / cancel / status ──────────────────────────────────

    def place_order(self, side: str, symbol: str, price: float,
                    amount: float, order_type: str = "limit",
                    client_order_id: str | None = None) -> OrderResult:
        """
        POST /v1/account/orders
        Limit order fields: symbol, type=LIMIT, side=BUY|SELL, price, quantity.
        """
        _validate_limit_order(side, symbol, price, amount)
        if order_type.lower() != "limit":
            raise ValueError("Only LIMIT orders are supported by this adapter")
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
        raw_order_id = (result.get("clientOrderId") or result.get("id")) if isinstance(result, dict) else None
        order_id = str(raw_order_id).strip() if raw_order_id is not None else ""
        # A successful HTTP/API envelope without a durable order identifier is
        # not a successful placement: recovery could not reconcile it safely.
        ok = resp.get("success") is True and isinstance(result, dict) and bool(order_id)
        return OrderResult(
            ok=ok, exchange="wallex", side=side, symbol=symbol,
            price=price, amount=amount,
            order_id=order_id if ok else None,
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
        # Spot order endpoints are documented with the legacy Token scheme.
        # Do not silently treat an Ed25519 API key as a legacy session token.
        self.spot_token = NOBITEX_SPOT_TOKEN

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.spot_token:
            h["Authorization"] = f"Token {self.spot_token}"
        return h

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        method = method.upper()
        allowed = {
            ("POST", "/market/orders/add"),
            ("POST", "/market/orders/update-status"),
            ("POST", "/market/orders/status"),
            ("GET", "/market/orders/list"),
            ("GET", "/market/trades/list"),
        }
        route = path.split("?", 1)[0]
        if (method, route) not in allowed:
            raise RuntimeError("Nobitex endpoint is not allow-listed")
        is_mutation = (method, route) in {
            ("POST", "/market/orders/add"),
            ("POST", "/market/orders/update-status"),
        }
        if is_mutation and not ENABLE_LIVE_TRADING:
            raise RuntimeError("LIVE_LOCKED: ENABLE_LIVE_TRADING is false")
        if not self.spot_token:
            raise RuntimeError("NOBITEX_SPOT_TOKEN is not configured; legacy spot-order token is separate from the Ed25519 API key")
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

    def get_depths(self, symbols: list[str], max_workers: int = 32) -> dict[str, dict]:
        """Fetch individual public books concurrently as a fallback to /v3/orderbook/all.

        Only books with a valid exchange lastUpdate no older than 180 seconds are
        returned. Missing/failed symbols are omitted so the scanner rejects them
        individually; no stale or timestamp-less book is ever substituted.
        """
        import concurrent.futures
        import logging

        started = time.time()
        accepted: dict[str, dict] = {}
        rejected_reasons: dict[str, int] = {}

        def fetch(symbol: str) -> tuple[str, dict | None, str | None]:
            try:
                payload = self.get_depth(symbol)
            except Exception as exc:
                # Keep diagnostics aggregate and non-sensitive; never log response bodies.
                detail = str(exc)
                import re
                http_match = re.search(r"\bHTTP\s+(\d{3})\b", detail, re.IGNORECASE)
                http_code = int(http_match.group(1)) if http_match else None
                reason = f"http_{http_code}" if http_code is not None else f"request_{type(exc).__name__}"
                return symbol, None, reason
            if not isinstance(payload, dict):
                return symbol, None, "invalid_payload"
            if payload.get("status", "ok") != "ok":
                return symbol, None, "exchange_status_error"
            raw_stamp = payload.get("lastUpdate")
            if raw_stamp is None:
                return symbol, None, "timestamp_missing"
            try:
                stamp = float(raw_stamp)
                if stamp > 10_000_000_000:
                    stamp /= 1000.0
            except (TypeError, ValueError, OverflowError):
                return symbol, None, "timestamp_invalid"
            age = time.time() - stamp
            if not math.isfinite(age):
                return symbol, None, "timestamp_invalid"
            if age < -30:
                return symbol, None, "timestamp_future"
            if age > 180:
                return symbol, None, "timestamp_stale"
            if not isinstance(payload.get("bids"), list) or not payload["bids"]:
                return symbol, None, "bids_empty"
            if not isinstance(payload.get("asks"), list) or not payload["asks"]:
                return symbol, None, "asks_empty"
            return symbol, payload, None

        unique_symbols = sorted({str(x).strip().upper() for x in symbols if str(x).strip()})
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, min(int(max_workers), 32))
        ) as pool:
            futures = {pool.submit(fetch, symbol): symbol for symbol in unique_symbols}
            for future in concurrent.futures.as_completed(futures):
                try:
                    key, book, reason = future.result()
                    if book is None:
                        category = reason or "unknown"
                        rejected_reasons[category] = rejected_reasons.get(category, 0) + 1
                    else:
                        accepted[key] = book
                except Exception as exc:
                    category = f"worker_{type(exc).__name__}"
                    rejected_reasons[category] = rejected_reasons.get(category, 0) + 1

        rejected = sum(rejected_reasons.values())
        elapsed = time.time() - started
        # Individual responses must form a bounded collection, not a long-running
        # mixture of snapshots. The exchange timestamps are independently checked
        # above; this cap also prevents an excessively slow fallback cycle.
        if elapsed > 180:
            raise RuntimeError(
                f"Nobitex individual-book fallback exceeded 180 seconds ({elapsed:.1f}s)"
            )
        logging.getLogger("live.exchanges").warning(
            "NOBITEX INDIVIDUAL-BOOK FALLBACK | requested=%d accepted=%d rejected=%d "
            "rejection_reasons=%s elapsed_seconds=%.2f max_age_seconds=180",
            len(unique_symbols), len(accepted), rejected,
            ",".join(f"{key}:{value}" for key, value in sorted(rejected_reasons.items())) or "none",
            elapsed,
        )
        if not accepted:
            raise RuntimeError("Nobitex individual-book fallback returned no fresh valid books")
        return accepted

    def get_markets(self) -> list[str]:
        """Return open Nobitex symbols; fall back to fresh all-books after stats timeouts."""
        import json

        url = f"{self.base}/market/stats"
        req = Request(url, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
        try:
            with urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                payload = json.loads(resp.read())
        except (TimeoutError, OSError) as stats_error:
            # The public stats endpoint can time out independently of order-book
            # delivery. The documented all-books endpoint also supplies lastUpdate,
            # so use only books demonstrably updated within the scanner freshness cap.
            fallback_url = f"{self.base}/v3/orderbook/all"
            fallback_req = Request(
                fallback_url,
                headers={"Accept": "application/json", "Cache-Control": "no-cache"},
            )
            try:
                with urlopen(fallback_req, timeout=HTTP_TIMEOUT) as resp:
                    books_payload = json.loads(resp.read())
            except Exception as fallback_error:
                raise RuntimeError(
                    "Nobitex market stats and all-orderbooks fallback both failed"
                ) from fallback_error
            if not isinstance(books_payload, dict) or books_payload.get("status") != "ok":
                raise RuntimeError("Nobitex all-orderbooks fallback response was not successful")
            now_ms = time.time() * 1000.0
            symbols = []
            for market, book in books_payload.items():
                if market == "status" or not isinstance(book, dict):
                    continue
                try:
                    updated_ms = float(book.get("lastUpdate"))
                except (TypeError, ValueError, OverflowError):
                    continue
                age_seconds = (now_ms - updated_ms) / 1000.0
                if not math.isfinite(age_seconds) or age_seconds < 0 or age_seconds > 180:
                    continue
                if not isinstance(book.get("bids"), list) or not book["bids"]:
                    continue
                if not isinstance(book.get("asks"), list) or not book["asks"]:
                    continue
                raw_symbol = str(market).upper().replace("_", "").replace("-", "")
                if raw_symbol.endswith("IRT"):
                    symbol = raw_symbol[:-3] + "TMN"
                elif raw_symbol.endswith("RLS"):
                    symbol = raw_symbol[:-3] + "TMN"
                else:
                    symbol = raw_symbol
                if symbol and symbol != "GLOBAL":
                    symbols.append(symbol)
            if not symbols:
                raise RuntimeError(
                    "Nobitex all-orderbooks fallback contained no books updated within 180 seconds"
                ) from stats_error
            return sorted(set(symbols))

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
            # Use the dedicated documented bulk method. get_depth("all") would
            # incorrectly request /v3/orderbook/ALL rather than /v3/orderbook/all.
            try:
                payload = self.get_all_depths()
            except Exception as bulk_exc:
                raise RuntimeError(
                    f"USDTIRT single-market request failed ({single_error}); "
                    f"bulk orderbook fallback failed ({bulk_exc})"
                ) from bulk_exc
            book = payload.get("USDTTMN", payload.get("USDTIRT")) if isinstance(payload, dict) else None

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
        _validate_limit_order(side, symbol, price, amount)
        if order_type.lower() != "limit":
            raise ValueError("Only limit orders are supported by this adapter")
        src, dst = self._split_symbol(symbol)
        payload = {
            "type": side.lower(),
            "execution": "limit",
            "srcCurrency": src,
            "dstCurrency": dst,
            "amount": str(amount),
            # Scanner-facing TMN prices are in Toman, while Nobitex's RLS
            # spot API requires Rial. Convert exactly once at this API edge.
            "price": format(Decimal(str(price)) * (Decimal("10") if dst == "rls" else Decimal("1")), "f"),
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

    def list_orders(self, *, status: str = "all", page: int = 1,
                    page_size: int = 1000) -> list[dict]:
        """Read one page of the official Nobitex order history (GET only)."""
        if status not in ("all", "open", "done", "close"):
            raise ValueError("unsupported Nobitex order-list status")
        if not isinstance(page, int) or page < 1:
            raise ValueError("page must be a positive integer")
        if not isinstance(page_size, int) or not 1 <= page_size <= 1000:
            raise ValueError("page_size must be between 1 and 1000")
        query = urlencode({
            "status": status, "details": 2, "page": page,
            "pageSize": page_size, "order": "-id",
        })
        response = self._request("GET", "/market/orders/list?" + query)
        if not isinstance(response, dict) or response.get("status") != "ok":
            raise RuntimeError("Nobitex order history lookup failed")
        orders = response.get("orders")
        if not isinstance(orders, list) or any(not isinstance(item, dict) for item in orders):
            raise RuntimeError("Nobitex order history response is malformed")
        return orders

    def list_trades(self, symbol: str | None = None,
                    from_id: int | None = None) -> list[dict]:
        """Read one bounded page of the authenticated user's recent spot trades.

        Nobitex documents a three-day window and a fromId lower-bound cursor.
        Raw fee and currency fields are preserved; callers must not assume a
        fee currency or infer a tier from a single trade. This method performs
        one GET only; pagination is controlled explicitly by the caller.
        """
        params = {}
        if symbol:
            src_currency, dst_currency = self._split_symbol(symbol)
            params.update({"srcCurrency": src_currency, "dstCurrency": dst_currency})
        if from_id is not None:
            if isinstance(from_id, bool) or not isinstance(from_id, int) or from_id < 1:
                raise ValueError("from_id must be a positive integer")
            params["fromId"] = from_id
        query = urlencode(params)
        path = "/market/trades/list" + (("?" + query) if query else "")
        response = self._request("GET", path)
        if not isinstance(response, dict) or response.get("status") != "ok":
            raise RuntimeError("Nobitex recent trade lookup failed")
        trades = response.get("trades")
        if not isinstance(trades, list) or any(not isinstance(item, dict) for item in trades):
            raise RuntimeError("Nobitex recent trade response is malformed")
        return trades

    def order_status(self, order_id: int | str | None = None,
                     client_order_id: str | None = None) -> dict:
        """Read by exchange ID; fall back to bounded history for terminal client IDs.

        Nobitex documents clientOrderId status lookup as experimental and limited
        to open/active/inactive orders. A missing result is therefore not proof
        that an order was never accepted. Search recent all-status history pages;
        if still absent, return an explicitly unresolved snapshot for quarantine.
        """
        if (order_id is None) == (client_order_id is None):
            raise ValueError("provide exactly one of order_id or client_order_id")
        identifier = str(order_id if order_id is not None else client_order_id).strip()
        if not identifier:
            raise ValueError("order identifier must not be empty")
        if order_id is not None:
            return self.get_order(identifier)

        direct = self.get_order(identifier)
        if isinstance(direct, dict) and direct.get("id") is not None:
            return direct

        # Do not resubmit if history cannot prove the order's absence.
        for page in range(1, 6):
            orders = self.list_orders(status="all", page=page, page_size=1000)
            match = next(
                (item for item in orders
                 if str(item.get("clientOrderId") or "") == identifier),
                None,
            )
            if match is not None:
                return match
            if len(orders) < 1000:
                break
        return {"status": "unresolved", "clientOrderId": identifier}
