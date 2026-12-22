"""Read-only authenticated account access for Wallex and Nobitex.

Nobitex API-key requests are signed with Ed25519. This module deliberately
exposes balances and order reconciliation only; it cannot place/cancel orders,
withdraw, or transfer assets.
"""
from __future__ import annotations

import base64
import json
import os
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from config import (
    WALLEX_API_KEY, WALLEX_BASE, NOBITEX_API_KEY, NOBITEX_BASE, HTTP_TIMEOUT,
)

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:  # pragma: no cover - dependency is installed in CI/runtime
    Ed25519PrivateKey = None


class AccountAPIError(RuntimeError):
    pass


def _json_request(url: str, headers: dict, method: str = "GET",
                  payload: dict | None = None, raw_data: bytes | None = None,
                  get_attempts: int | None = None,
                  get_timeout: float | None = None) -> dict:
    if raw_data is not None and payload is not None:
        raise ValueError("Pass payload or raw_data, not both")
    data = raw_data if raw_data is not None else (
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if payload is not None else None
    )
    req = Request(url, data=data, headers=headers, method=method)
    is_read_only_get = method.upper() == "GET"
    attempts = (max(1, int(get_attempts)) if get_attempts is not None else 4) if is_read_only_get else 1
    request_timeout = (
        float(get_timeout) if get_timeout is not None
        else max(float(HTTP_TIMEOUT), 15.0)
    ) if is_read_only_get else HTTP_TIMEOUT
    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=request_timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            # Keep diagnostics useful without logging response bodies or credentials.
            raw_detail = exc.read().decode("utf-8", "replace")
            safe_detail = ""
            try:
                error_data = json.loads(raw_detail)
                if isinstance(error_data, dict):
                    candidate = next(
                        (error_data.get(key) for key in ("message", "code", "error", "detail")
                         if isinstance(error_data.get(key), (str, int))),
                        "",
                    )
                    safe_detail = str(candidate)
            except (json.JSONDecodeError, TypeError):
                pass
            # Do not emit long opaque values that could be tokens or signatures.
            import re
            safe_detail = re.sub(r"[A-Za-z0-9_./+=:-]{25,}", "[redacted]", safe_detail)
            safe_detail = " ".join(safe_detail.split())[:160]
            suffix = f" ({safe_detail})" if safe_detail else ""
            error = AccountAPIError(f"HTTP {exc.code}{suffix}")
            # Preserve only safe metadata needed for clock correction/retry.
            error.server_date = exc.headers.get("Date") if exc.headers else None
            error.status_code = exc.code
            if is_read_only_get and exc.code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                time.sleep(0.5 * (2 ** attempt))
                continue
            raise error from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            if is_read_only_get and attempt + 1 < attempts:
                time.sleep(0.5 * (2 ** attempt))
                continue
            raise AccountAPIError(f"Account API request failed: {type(exc).__name__}") from exc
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


def _decode_private_key(value: str) -> bytes:
    """Decode a base64url Ed25519 seed (32 bytes); accept 64-byte secret keys too."""
    value = value.strip()
    if not value:
        raise AccountAPIError("NOBITEX_API_PRIVATE_KEY is not configured")
    if value.startswith("-----BEGIN"):
        raise AccountAPIError("PEM private keys are not supported; use the API panel's encoded private key")
    padded = value + "=" * (-len(value) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception as exc:
        raise AccountAPIError("Nobitex private key is not valid URL-safe Base64") from exc
    if len(raw) == 64:
        raw = raw[:32]
    if len(raw) != 32:
        raise AccountAPIError(
            f"Nobitex Ed25519 private key must decode to 32 bytes (got {len(raw)})"
        )
    return raw


def _nobitex_signature(private_key: str, message: bytes) -> str:
    if Ed25519PrivateKey is None:
        raise AccountAPIError("Missing dependency: install cryptography")
    seed = _decode_private_key(private_key)
    signature = Ed25519PrivateKey.from_private_bytes(seed).sign(message)
    return base64.urlsafe_b64encode(signature).decode("ascii")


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

    def taker_fee_ceiling(self) -> tuple[float, int]:
        """Return the maximum authenticated taker fee across markets.

        The triangle scanner consumes existing order-book liquidity, so every
        leg is a taker. Applying the account's highest market taker rate to all
        legs is intentionally conservative when market-specific rates differ.
        """
        result = _require_wallex_ok(self._get("/v1/account/fee"))
        if not isinstance(result, dict):
            raise AccountAPIError("Wallex fee response is invalid")
        rates = []
        for market, details in result.items():
            if not isinstance(details, dict):
                continue
            try:
                rate = float(details.get("takerFeeRate"))
            except (TypeError, ValueError):
                continue
            if 0 <= rate < 1:
                rates.append(rate)
        if not rates:
            raise AccountAPIError("Wallex fee response contains no valid taker rates")
        return max(rates), len(rates)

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
        return _require_wallex_ok(self._get("/v1/account/orders/" + client_order_id))


class NobitexAccount:
    def __init__(self):
        self.base = NOBITEX_BASE.rstrip("/")
        self.api_key = NOBITEX_API_KEY
        self.private_key = os.getenv("NOBITEX_API_PRIVATE_KEY", "")
        self.last_balance_summary_error = None

    def _request(self, path: str, method: str = "GET",
                 params: dict | None = None, payload: dict | None = None,
                 get_attempts: int | None = None,
                 get_timeout: float | None = None) -> dict:
        if not self.api_key:
            raise AccountAPIError("NOBITEX_API_KEY is not configured")
        if not self.private_key:
            raise AccountAPIError("NOBITEX_API_PRIVATE_KEY is not configured")
        query = "?" + urlencode(params) if params else ""
        request_path = path + query
        raw_body = (
            json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if payload is not None else b""
        )
        is_read_only_get = method.upper() == "GET"
        attempts = (
            max(1, int(get_attempts)) if get_attempts is not None else 4
        ) if is_read_only_get else 1
        request_timeout = (
            float(get_timeout) if get_timeout is not None
            else max(float(HTTP_TIMEOUT), 15.0)
        ) if is_read_only_get else HTTP_TIMEOUT
        clock_offset = 0.0
        clock_resynced = False

        for attempt in range(attempts):
            # Re-sign every GET attempt. Reusing a timestamp after a slow
            # network retry can exceed Nobitex's 30-second freshness window.
            timestamp = str(int(time.time() + clock_offset))
            signed_message = (timestamp + method.upper() + request_path).encode("utf-8") + raw_body
            signature = _nobitex_signature(self.private_key, signed_message)
            headers = {
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "TraderBot/ValexNobitexArb-1.0",
                "Nobitex-Key": self.api_key,
                "Nobitex-Signature": signature,
                "Nobitex-Timestamp": timestamp,
            }
            try:
                result = _json_request(
                    self.base + request_path, headers, method,
                    raw_data=raw_body if payload is not None else None,
                    # Retry outside this function so every signed GET gets a
                    # fresh timestamp and signature.
                    get_attempts=1 if is_read_only_get else None,
                    get_timeout=request_timeout if is_read_only_get else None,
                )
                return _require_nobitex_ok(result)
            except AccountAPIError as exc:
                message = str(exc).lower()
                server_date = getattr(exc, "server_date", None)
                if (
                    is_read_only_get and not clock_resynced
                    and "timestamp" in message and server_date
                ):
                    try:
                        from email.utils import parsedate_to_datetime
                        server_epoch = parsedate_to_datetime(server_date).timestamp()
                        clock_offset = server_epoch - time.time()
                        clock_resynced = True
                        if attempt + 1 < attempts:
                            continue
                    except (TypeError, ValueError, OverflowError):
                        pass
                status_code = getattr(exc, "status_code", None)
                transient = (
                    "account api request failed:" in message
                    or status_code in (429, 500, 502, 503, 504)
                )
                if is_read_only_get and transient and attempt + 1 < attempts:
                    time.sleep(0.5 * (2 ** attempt))
                    continue
                raise
        raise AccountAPIError("Nobitex request attempts exhausted")

    def _get(self, path: str, params: dict | None = None, *,
             get_attempts: int | None = None,
             get_timeout: float | None = None) -> dict:
        return self._request(path, "GET", params=params,
                             get_attempts=get_attempts, get_timeout=get_timeout)

    def _readonly_post(self, path: str, payload: dict) -> dict:
        # POST endpoints are explicitly allow-listed and read-only.
        if path not in ("/users/wallets/list", "/v2/wallets", "/users/wallets/balance", "/market/orders/status"):
            raise AccountAPIError("POST is blocked except allow-listed read-only account lookups")
        return self._request(path, "POST", payload=payload)

    def profile_summary(self) -> dict:
        """Return only non-sensitive profile metadata; never expose PII."""
        data = self._get("/users/profile")
        profile = data.get("profile")
        if not isinstance(profile, dict):
            raise AccountAPIError("Nobitex profile response is invalid")
        return {
            "available": True,
            "profile_fields": sorted(profile.keys()),
            "has_user_id": bool(profile.get("id") or profile.get("uid")),
        }

    def balances(self) -> list[dict]:
        # Probe each documented wallet category using read-only endpoints.
        # Keep the wallet type with each row for later balance reconciliation.
        collected: list[dict] = []
        for wallet_type in ("spot",):
            # Official docs: GET /users/wallets/list returns the complete wallet list.
            try:
                data = self._get("/users/wallets/list")
            except AccountAPIError as exc:
                raise AccountAPIError(f"/users/wallets/list: {exc}") from exc
            wallets = data.get("wallets")
            if not isinstance(wallets, list):
                raise AccountAPIError(
                    f"Nobitex {wallet_type} wallet response has no wallets list"
                )
            collected.extend(
                {"wallet_type": wallet_type, **row}
                for row in wallets if isinstance(row, dict)
            )

        # The list endpoint can occasionally return a partial wallet set.
        # Cross-check the read-only summary endpoint and merge missing currencies.
        # Nobitex documents /v2/wallets as an alternative wallet listing endpoint.
        # Official API documents GET /v2/wallets (not POST).
        try:
            # This endpoint is an optional cross-check. Keep it bounded so an
            # unavailable secondary endpoint cannot delay the primary wallet
            # balance result for a full four-attempt retry cycle.
            summary = self._get("/v2/wallets", get_attempts=1, get_timeout=5.0)
            self.last_balance_summary_error = None
        except AccountAPIError as exc:
            # The primary documented wallet-list endpoint already succeeded.
            # Treat the secondary summary as an optional cross-check: if it is
            # unavailable, retain the primary rows. Missing currencies remain
            # absent and therefore cannot increase the balance-gated trade size.
            self.last_balance_summary_error = type(exc).__name__
            summary = {}
        rows = summary.get("wallets")
        summary_rows = []
        if isinstance(rows, dict):
            summary_rows = [
                {"wallet_type": "summary", "currency": str(currency).lower(),
                 **(row if isinstance(row, dict) else {})}
                for currency, row in rows.items()
            ]

        merged: dict[str, dict] = {}
        for row in summary_rows:
            currency = str(row.get("currency", "")).lower()
            if currency:
                merged[currency] = row
        for row in collected:
            currency = str(row.get("currency", "")).lower()
            if currency:
                # Prefer detailed spot/list fields over summary fields.
                merged[currency] = {**merged.get(currency, {}), **row}
        if merged:
            return list(merged.values())
        return collected

    def wallet_balance(self, currency: str) -> dict:
        """Read one currency wallet balance; this endpoint does not place orders."""
        code = str(currency).strip().lower()
        if not code or not code.isalnum():
            raise ValueError("currency must be an alphanumeric asset code")
        data = self._readonly_post("/users/wallets/balance", {"currency": code})
        if "balance" not in data:
            raise AccountAPIError("Nobitex wallet-balance response has no balance field")
        return data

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
