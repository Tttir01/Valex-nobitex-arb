"""Deterministic local paper-order ledger. Never connects to exchange order endpoints."""
from __future__ import annotations

import copy
import json
import math
import os
import tempfile
import threading
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class PaperOrder:
    order_id: str
    client_order_id: str
    symbol: str
    exchange: str
    side: str
    quantity: float
    limit_price: float
    filled_quantity: float = 0.0
    average_fill_price: float = 0.0
    status: str = "open"


class PaperLedger:
    """Small persistent ledger with idempotent creation and guarded transitions."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._orders: dict[str, PaperOrder] = {}
        self._client_index: dict[str, str] = {}
        with self._guard():
            pass

    @contextmanager
    def _guard(self):
        """Serialize threads and processes, then refresh state while holding the file lock."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self.path.with_name(self.path.name + ".lock")
            with lock_path.open("a+b") as lock_file:
                if os.name == "nt":
                    import msvcrt
                    lock_file.seek(0, os.SEEK_END)
                    if lock_file.tell() == 0:
                        lock_file.write(b"\0")
                        lock_file.flush()
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                    try:
                        self._load()
                        yield
                    finally:
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                    try:
                        self._load()
                        yield
                    finally:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._orders = {}
            self._client_index = {}
            return
        if (not isinstance(raw, dict) or raw.get("mode") != "paper"
                or not isinstance(raw.get("orders"), list)):
            raise ValueError("Invalid paper ledger format")

        # Build and validate a complete replacement before touching in-memory state.
        orders: dict[str, PaperOrder] = {}
        client_index: dict[str, str] = {}
        for item in raw["orders"]:
            if not isinstance(item, dict):
                raise ValueError("Invalid paper ledger order record")
            try:
                order = PaperOrder(**item)
            except (TypeError, KeyError) as exc:
                raise ValueError("Invalid paper ledger order record") from exc
            if (not order.order_id or not order.client_order_id
                    or order.order_id in orders
                    or order.client_order_id in client_index):
                raise ValueError("Duplicate or empty paper ledger order identifier")
            if (not math.isfinite(order.quantity) or not math.isfinite(order.limit_price)
                    or not math.isfinite(order.filled_quantity)
                    or not math.isfinite(order.average_fill_price)
                    or order.quantity <= 0 or order.limit_price <= 0
                    or order.filled_quantity < 0 or order.filled_quantity > order.quantity
                    or order.average_fill_price < 0
                    or order.status not in ("open", "partially_filled", "filled", "canceled")):
                raise ValueError("Invalid paper ledger order values")
            orders[order.order_id] = order
            client_index[order.client_order_id] = order.order_id
        self._orders = orders
        self._client_index = client_index

    @contextmanager
    def _transaction(self):
        """Rollback in-memory mutations if the atomic persistence step fails."""
        previous_orders = copy.deepcopy(self._orders)
        previous_client_index = self._client_index.copy()
        try:
            yield
            self._save()
        except BaseException:
            self._orders = previous_orders
            self._client_index = previous_client_index
            raise

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"mode": "paper", "orders": [asdict(x) for x in self._orders.values()]}
        fd, tmp = tempfile.mkstemp(prefix=self.path.name, dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def create_order(self, *, client_order_id: str, symbol: str, exchange: str,
                     side: str, quantity: float, limit_price: float) -> PaperOrder:
        if not client_order_id.strip() or not symbol.strip() or not exchange.strip():
            raise ValueError("client_order_id, symbol and exchange are required")
        if side.lower() not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        if not math.isfinite(quantity) or not math.isfinite(limit_price) or quantity <= 0 or limit_price <= 0:
            raise ValueError("quantity and limit_price must be finite and positive")
        with self._guard():
            existing_id = self._client_index.get(client_order_id)
            if existing_id:
                existing = self._orders[existing_id]
                expected = (symbol.upper(), exchange.lower(), side.lower(), float(quantity), float(limit_price))
                actual = (existing.symbol, existing.exchange, existing.side, existing.quantity, existing.limit_price)
                if expected != actual:
                    raise ValueError("client_order_id already used with different order parameters")
                return PaperOrder(**asdict(existing))
            order = PaperOrder(
                order_id="paper-" + uuid.uuid4().hex,
                client_order_id=client_order_id,
                symbol=symbol.upper(), exchange=exchange.lower(), side=side.lower(),
                quantity=float(quantity), limit_price=float(limit_price))
            with self._transaction():
                self._orders[order.order_id] = order
                self._client_index[client_order_id] = order.order_id
            return PaperOrder(**asdict(order))

    def apply_fill(self, order_id: str, quantity: float, price: float) -> PaperOrder:
        if not math.isfinite(quantity) or not math.isfinite(price) or quantity <= 0 or price <= 0:
            raise ValueError("fill quantity and price must be finite and positive")
        with self._guard():
            order = self._get(order_id)
            if order.status not in ("open", "partially_filled"):
                raise ValueError("only open or partially filled orders can receive fills")
            remaining = order.quantity - order.filled_quantity
            if quantity > remaining + max(1e-12, order.quantity * 1e-10):
                raise ValueError("fill exceeds remaining order quantity")
            with self._transaction():
                total = order.filled_quantity + quantity
                order.average_fill_price = (
                    order.average_fill_price * order.filled_quantity + price * quantity
                ) / total
                order.filled_quantity = min(order.quantity, total)
                order.status = "filled" if order.filled_quantity >= order.quantity - max(1e-12, order.quantity * 1e-10) else "partially_filled"
            return PaperOrder(**asdict(order))

    def cancel_order(self, order_id: str) -> PaperOrder:
        with self._guard():
            order = self._get(order_id)
            if order.status not in ("open", "partially_filled"):
                raise ValueError("only open or partially filled orders can be canceled")
            with self._transaction():
                order.status = "canceled"
            return PaperOrder(**asdict(order))

    def get_order(self, order_id: str) -> PaperOrder:
        with self._guard():
            return PaperOrder(**asdict(self._get(order_id)))

    def list_orders(self) -> list[PaperOrder]:
        with self._guard():
            return [PaperOrder(**asdict(x)) for x in self._orders.values()]

    def reconcile(self) -> dict[str, Any]:
        """Validate local persisted invariants; no exchange API is called."""
        with self._guard():
            errors = []
            seen_clients = set()
            for order in self._orders.values():
                if order.client_order_id in seen_clients:
                    errors.append("duplicate client_order_id")
                seen_clients.add(order.client_order_id)
                if order.filled_quantity < 0 or order.filled_quantity > order.quantity:
                    errors.append(f"{order.order_id}: invalid filled quantity")
                if order.status == "filled" and order.filled_quantity < order.quantity - 1e-10:
                    errors.append(f"{order.order_id}: filled status mismatch")
                if order.status == "open" and order.filled_quantity > 0:
                    errors.append(f"{order.order_id}: open order has fills")
                if order.status == "partially_filled" and not (0 < order.filled_quantity < order.quantity):
                    errors.append(f"{order.order_id}: partial status mismatch")
                if order.status not in ("open", "partially_filled", "filled", "canceled"):
                    errors.append(f"{order.order_id}: unknown status")
            return {"ok": not errors, "mode": "paper", "orders": len(self._orders),
                    "open": sum(x.status == "open" for x in self._orders.values()),
                    "partially_filled": sum(x.status == "partially_filled" for x in self._orders.values()),
                    "filled": sum(x.status == "filled" for x in self._orders.values()),
                    "canceled": sum(x.status == "canceled" for x in self._orders.values()),
                    "errors": errors}

    def _get(self, order_id: str) -> PaperOrder:
        try:
            return self._orders[order_id]
        except KeyError:
            raise KeyError("paper order not found") from None
