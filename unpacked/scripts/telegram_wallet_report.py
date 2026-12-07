"""Send a private, read-only wallet snapshot to the configured Telegram owner."""
from __future__ import annotations
import json
import os
import urllib.request
from decimal import Decimal, InvalidOperation
from live.account import WallexAccount, NobitexAccount

BOT = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]

def dec(value):
    try:
        n = Decimal(str(value if value is not None else "0"))
        return n if n.is_finite() and n >= 0 else Decimal(0)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(0)

def fmt(n):
    return f"{n:,.8f}".rstrip("0").rstrip(".") if n else "0"

def wallex_rows():
    balances = WallexAccount().balances()
    out = []
    for asset, row in balances.items():
        if not isinstance(row, dict):
            continue
        total = dec(row.get("value", row.get("balance", row.get("total", 0))))
        locked = dec(row.get("locked", row.get("freeze", 0)))
        free = dec(row.get("availableBalance", row.get("available", max(Decimal(0), total-locked))))
        if asset.upper() in ("TMN", "IRT"):
            asset = "TMN"
        if total or free or locked:
            out.append((str(asset).upper(), free, locked, total or free+locked))
    return out

def nobitex_rows():
    wallets = NobitexAccount().balances()
    merged = {}
    for row in wallets:
        if not isinstance(row, dict):
            continue
        asset = str(row.get("currency", "")).upper()
        if not asset:
            continue
        total = dec(row.get("balance", row.get("total", 0)))
        locked = dec(row.get("blocked", row.get("blockedBalance", 0)))
        free = dec(row.get("activeBalance", max(Decimal(0), total-locked)))
        if asset in ("RLS", "IRT", "TMN"):
            asset = "TMN"
            free, locked, total = free/10, locked/10, total/10
        old = merged.get(asset, (Decimal(0), Decimal(0), Decimal(0)))
        merged[asset] = (old[0]+free, old[1]+locked, old[2]+(total or free+locked))
    return [(a, *v) for a, v in merged.items() if any(v)]

def open_orders():
    lines = ["📋 سفارش‌های باز — فقط نمایش"]
    found = 0
    for name, account in (("والکس", WallexAccount()), ("نوبیتکس", NobitexAccount())):
        try:
            orders = account.open_orders()
            lines.append(f"🏦 {name}: {len(orders)} سفارش باز")
            for order in orders[:10]:
                if not isinstance(order, dict):
                    continue
                symbol = str(order.get("symbol") or order.get("pair") or
                             (str(order.get("srcCurrency", "")).upper() + "/" +
                              str(order.get("dstCurrency", "")).upper())).strip("/")
                side = str(order.get("side") or order.get("type") or "نامشخص")
                amount = order.get("amount", order.get("origQty", order.get("quantity", "—")))
                price = order.get("price", order.get("avgPrice", "—"))
                lines.append(f"• {symbol or 'نماد نامشخص'} | {side} | مقدار {amount} | قیمت {price}")
                found += 1
            if len(orders) > 10:
                lines.append(f"… و {len(orders)-10} سفارش دیگر")
        except Exception as exc:
            lines.append(f"🏦 {name}: دریافت ناموفق ({type(exc).__name__})")
    if not found and all("دریافت ناموفق" not in x for x in lines):
        lines.append("هیچ سفارش بازی گزارش نشد.")
    lines.append("🔒 این بخش فقط وضعیت را می‌خواند؛ هیچ سفارشی لغو یا ثبت نمی‌شود.")
    return lines

def section(name, rows):
    lines = [f"🏦 {name}"]
    if not rows:
        lines.append("موجودی قابل نمایش پیدا نشد.")
        return lines
    rows.sort(key=lambda x: x[0])
    for asset, free, locked, total in rows:
        unit = "تومان" if asset == "TMN" else asset
        lines.append(f"• {asset}: آزاد {fmt(free)} | مسدود {fmt(locked)} | کل {fmt(total)} {unit}")
    fiat = next((r[1] for r in rows if r[0] == "TMN"), Decimal(0))
    lines.append(f"💵 موجودی آزاد تومانی: {fmt(fiat)} تومان")
    return lines

def send(text):
    # Telegram sendMessage has a 4096-character limit; split at line boundaries.
    chunks = []
    current = ""
    for line in str(text).splitlines():
        candidate = (current + "\\n" + line).strip() if current else line
        if len(candidate) > 3500 and current:
            chunks.append(current)
            current = line[:3500]
        else:
            current = candidate
    if current:
        chunks.append(current)
    for chunk in chunks:
        payload = json.dumps({"chat_id": CHAT, "text": chunk, "disable_web_page_preview": True}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{BOT}/sendMessage", data=payload,
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            raise RuntimeError("Telegram delivery failed")

def main():
    target = os.getenv("EXCHANGE", "both").lower()
    parts = ["📒 گزارش کیف پول — فقط‌خواندنی", "زمان: UTC"]
    if target in ("wallex", "both"):
        try: parts += section("والکس", wallex_rows())
        except Exception as exc: parts += ["🏦 والکس", f"⚠️ دریافت موجودی ناموفق: {type(exc).__name__}"]
    if target in ("nobitex", "both"):
        try: parts += section("نوبیتکس", nobitex_rows())
        except Exception as exc: parts += ["🏦 نوبیتکس", f"⚠️ دریافت موجودی ناموفق: {type(exc).__name__}"]
    if target == "orders":
        parts = ["📒 گزارش سفارش‌های باز — فقط‌خواندنی", "زمان: UTC"] + open_orders()
    parts += ["🔒 فقط دریافت اطلاعات؛ هیچ سفارش یا انتقالی انجام نشده است."]
    send("\n".join(parts))

if __name__ == "__main__":
    main()
