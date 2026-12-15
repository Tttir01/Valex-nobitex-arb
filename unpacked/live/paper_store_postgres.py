"""Atomic Supabase-backed Toman paper execution journal.

This module writes simulated fills only. It never calls exchange order endpoints.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from typing import Any


class PostgresFiatPaperStore:
    def __init__(self, dsn: str | None = None):
        self.dsn = (dsn or os.getenv("SUPABASE_DB_URL", "")).strip()
        if not self.dsn:
            raise ValueError("SUPABASE_DB_URL is required for persistent paper execution")
        try:
            import psycopg  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("POSTGRES_DRIVER_MISSING") from exc

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.dsn, connect_timeout=10, sslmode="require",
                               row_factory=dict_row)

    def record_pair(self, *, execution_id: str, symbol: str,
                    buy_exchange: str, sell_exchange: str, quantity: float,
                    buy_price: float, sell_price: float, buy_cost: float,
                    sell_proceeds: float, gross: float, fees: float,
                    slippage_cost: float, transfer_cost: float,
                    net: float, max_daily_loss: float,
                    cooldown_seconds: int) -> dict[str, Any]:
        values = (quantity, buy_price, sell_price, buy_cost, sell_proceeds,
                  gross, fees, slippage_cost, transfer_cost, net, max_daily_loss)
        if not execution_id or not symbol or not all(math.isfinite(float(x)) for x in values):
            raise ValueError("invalid paper execution values")
        if quantity <= 0 or buy_price <= 0 or sell_price <= 0:
            raise ValueError("paper quantity and prices must be positive")
        buy_exchange, sell_exchange = buy_exchange.lower(), sell_exchange.lower()
        if buy_exchange not in ("wallex", "nobitex") or sell_exchange not in ("wallex", "nobitex") or buy_exchange == sell_exchange:
            raise ValueError("paper pair must use distinct Wallex/Nobitex venues")
        from psycopg.types.json import Jsonb

        now = datetime.now(timezone.utc)
        today = now.date()
        buy_id, sell_id = execution_id + "-buy", execution_id + "-sell"
        metadata = {
            "mode": "paper", "execution_id": execution_id,
            "gross_pnl_toman": float(gross), "fees_toman": float(fees),
            "slippage_cost_toman": float(slippage_cost),
            "transfer_cost_toman": float(transfer_cost),
            "net_pnl_toman": float(net),
        }
        with self._connect() as db:
            # Serialize all Toman paper risk decisions across ephemeral runners.
            db.execute("select pg_advisory_xact_lock(hashtext('arbix:fiat-paper-risk'))")
            db.execute(
                """insert into private.paper_risk_state
                   (state_key,day,daily_pnl_toman,trade_count,last_trade_ts,recorded_execution_ids)
                   values ('fiat-toman',%s,0,0,null,'{}'::text[])
                   on conflict (state_key) do nothing""", (today,)
            )
            risk = db.execute(
                "select * from private.paper_risk_state where state_key='fiat-toman' for update"
            ).fetchone()
            if not risk:
                raise RuntimeError("PAPER_RISK_STATE_UNAVAILABLE")
            existing = db.execute(
                "select count(*)::int as n from private.paper_orders where execution_id=%s",
                (execution_id,)
            ).fetchone()["n"]
            if existing:
                rows = db.execute(
                    "select count(*)::int as n from private.paper_orders where execution_id=%s and status='filled'",
                    (execution_id,)
                ).fetchone()
                if existing != 2 or rows["n"] != 2:
                    raise RuntimeError("PAPER_PAIR_INCOMPLETE_QUARANTINED")
                if risk["day"] == today:
                    daily = float(risk["daily_pnl_toman"])
                    count = int(risk["trade_count"])
                else:
                    daily, count = 0.0, 0
                db.execute(
                    """insert into private.paper_execution_events
                       (execution_id,event_type,event_data)
                       values (%s,'paper_pair_replayed',%s)""",
                    (execution_id, Jsonb({"duplicate": True, "mode": "paper"}))
                )
                return {"executed": True, "paper": True, "duplicate": True,
                        "daily_pnl_toman": daily, "trade_count": count,
                        "message": "PAPER ONLY — durable pair already recorded."}

            daily = float(risk["daily_pnl_toman"]) if risk["day"] == today else 0.0
            count = int(risk["trade_count"]) if risk["day"] == today else 0
            last_trade = risk["last_trade_ts"] if risk["day"] == today else None
            loss_limit = abs(float(max_daily_loss))
            if daily <= -loss_limit:
                return {"executed": False, "error": f"FIAT_PAPER_DAILY_LOSS_LIMIT ({daily:.0f} Toman)"}
            projected_daily = daily + float(net)
            if projected_daily <= -loss_limit:
                return {
                    "executed": False,
                    "error": (
                        "FIAT_PAPER_PROJECTED_DAILY_LOSS_LIMIT "
                        f"(current={daily:.0f}, projected={projected_daily:.0f}, "
                        f"limit={loss_limit:.0f} Toman)"
                    ),
                }
            if last_trade is not None:
                elapsed = (now - last_trade).total_seconds()
                remaining = int(cooldown_seconds - elapsed)
                if remaining > 0:
                    return {"executed": False, "error": f"FIAT_PAPER_COOLDOWN ({remaining}s)"}

            for client_id, venue, side, price, value in (
                (buy_id, buy_exchange, "buy", buy_price, buy_cost),
                (sell_id, sell_exchange, "sell", sell_price, sell_proceeds),
            ):
                db.execute(
                    """insert into private.paper_orders
                       (client_order_id,execution_id,symbol,exchange,side,quantity,
                        limit_price,filled_quantity,average_fill_price,status,metadata)
                       values (%s,%s,%s,%s,%s,%s,%s,%s,%s,'filled',%s)""",
                    (client_id, execution_id, symbol.upper(), venue, side,
                     float(quantity), float(price), float(quantity), float(price), Jsonb(metadata))
                )
            new_daily = daily + float(net)
            new_count = count + 1
            db.execute(
                """update private.paper_risk_state set day=%s,daily_pnl_toman=%s,
                   trade_count=%s,last_trade_ts=%s,
                   recorded_execution_ids=array_append(
                     case when day=%s then recorded_execution_ids else '{}'::text[] end,%s),
                   updated_at=%s where state_key='fiat-toman'""",
                (today, new_daily, new_count, now, today, execution_id, now)
            )
            db.execute(
                """insert into private.paper_execution_events
                   (execution_id,event_type,event_data) values (%s,'paper_pair_recorded',%s)""",
                (execution_id, Jsonb(metadata))
            )
            return {"executed": True, "paper": True, "duplicate": False,
                    "daily_pnl_toman": new_daily, "trade_count": new_count,
                    "message": "FIAT PAPER SIMULATION ONLY — atomic durable fill; no exchange order sent."}
