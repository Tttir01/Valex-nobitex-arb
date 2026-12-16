#!/usr/bin/env node
"use strict";

const io = require("socket.io-client");

const SYMBOL = (process.env.WALLEX_PROBE_SYMBOL || "USDTTMN").trim().toUpperCase();
const WAIT_MS = Math.max(5000, Math.min(20000, Number(process.env.WALLEX_PROBE_WAIT_MS || 15000)));
const channels = ["buyDepth", "sellDepth", "trade", "marketCap"].map((suffix) => `${SYMBOL}@${suffix}`);
console.log(JSON.stringify({ event: "probe_start", symbol: SYMBOL, wait_ms: WAIT_MS, channels, mode: "public_read_only" }));

async function probeRestFreshness() {
  const endpoints = [
    { name: "markets", url: "https://api.wallex.ir/v1/markets" },
    { name: "single_depth", url: `https://api.wallex.ir/v1/depth?symbol=${encodeURIComponent(SYMBOL)}` },
    { name: "latest_trades", url: `https://api.wallex.ir/v1/trades?symbol=${encodeURIComponent(SYMBOL)}` }
  ];
  for (let round = 1; round <= 3; round++) {
    for (const endpoint of endpoints) {
      const started = Date.now();
      try {
        const response = await fetch(endpoint.url, {
          method: "GET",
          headers: {
            "Accept": "application/json",
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
            "User-Agent": "wallex-readonly-diagnostic/1.0"
          },
          signal: AbortSignal.timeout(10000),
          cache: "no-store"
        });
        const raw = await response.text();
        let payload = null;
        try { payload = JSON.parse(raw); } catch {}
        const receivedAt = Date.now();
        const headers = {
          date: response.headers.get("date"),
          age: response.headers.get("age"),
          cache_control: response.headers.get("cache-control"),
          cache_status: response.headers.get("x-cache-status"),
          server: response.headers.get("server"),
          etag: response.headers.get("etag")
        };
        const result = payload?.result || {};
        const trades = Array.isArray(result.latestTrades) ? result.latestTrades : [];
        const newest = trades.reduce((best, trade) => {
          const stamp = typeof trade?.timestamp === "string" ? Date.parse(trade.timestamp) : NaN;
          return Number.isFinite(stamp) && stamp > best ? stamp : best;
        }, 0);
        const marketStats = result.symbols?.[SYMBOL]?.stats || null;
        const book = endpoint.name === "single_depth" ? result : null;
        const ageSeconds = newest ? (receivedAt - newest) / 1000 : null;
        console.log(JSON.stringify({
          event: "rest_freshness_sample",
          round,
          endpoint: endpoint.name,
          status: response.status,
          ok: response.ok,
          elapsed_ms: receivedAt - started,
          headers,
          success: payload?.success === true,
          latest_trades_count: endpoint.name === "latest_trades" ? trades.length : undefined,
          newest_trade_timestamp: newest ? new Date(newest).toISOString() : null,
          newest_trade_age_seconds: ageSeconds,
          newest_trade_fresh_within_180s: ageSeconds !== null && ageSeconds >= -30 && ageSeconds <= 180,
          market_last_price: marketStats?.lastPrice ?? null,
          depth_bid_levels: Array.isArray(book?.bid) ? book.bid.length : null,
          depth_ask_levels: Array.isArray(book?.ask) ? book.ask.length : null,
          depth_has_exchange_timestamp: false
        }));
      } catch (error) {
        console.log(JSON.stringify({
          event: "rest_freshness_error",
          round,
          endpoint: endpoint.name,
          name: error?.name || null,
          message: error?.message || String(error),
          cause: error?.cause?.code || error?.cause?.message || null
        }));
      }
    }
    if (round < 3) await new Promise(resolve => setTimeout(resolve, 2000));
  }
}

async function diagnosePollingHandshake(eio) {
  const url = `https://api.wallex.ir/socket.io/?EIO=${eio}&transport=polling&t=${Date.now()}`;
  try {
    const response = await fetch(url, {
      method: "GET",
      headers: { "Accept": "*/*", "User-Agent": "wallex-readonly-diagnostic/1.0" },
      signal: AbortSignal.timeout(8000)
    });
    const body = (await response.text()).slice(0, 600);
    console.log(JSON.stringify({
      event: "polling_handshake",
      eio,
      status: response.status,
      content_type: response.headers.get("content-type"),
      server: response.headers.get("server"),
      via: response.headers.get("via"),
      cache_status: response.headers.get("x-cache-status"),
      body_preview: body
    }));
  } catch (error) {
    console.log(JSON.stringify({
      event: "polling_handshake_error",
      eio,
      name: error?.name || null,
      message: error?.message || String(error),
      cause: error?.cause?.code || error?.cause?.message || null
    }));
  }
}

(async () => {
  await probeRestFreshness();\n  await diagnosePollingHandshake(3);
  await diagnosePollingHandshake(4);
  startSocketProbe();
})();
const received = new Map(channels.map((channel) => [channel, null]));
let finished = false;
let timer;

function summarize(channel, data) {
  const keys = data && typeof data === "object" ? Object.keys(data) : [];
  let levels = 0;
  if (channel.endsWith("@buyDepth") || channel.endsWith("@sellDepth")) {
    levels = keys.filter((key) => /^\d+$/.test(key)).length;
    if (Array.isArray(data)) levels = data.length;
  }
  const isTrade = channel.endsWith("@trade");
  const rawTimestamp = isTrade && data && typeof data === "object" ? data.timestamp : null;
  const tradeTimestampValid = typeof rawTimestamp === "string" && Number.isFinite(Date.parse(rawTimestamp));
  return {
    channel,
    received_at: new Date().toISOString(),
    payload_type: Array.isArray(data) ? "array" : typeof data,
    top_level_keys: keys.slice(0, 12),
    levels,
    trade_timestamp: tradeTimestampValid ? rawTimestamp : null,
    valid: isTrade
      ? tradeTimestampValid
      : channel.endsWith("@marketCap")
        ? Boolean(data && typeof data === "object" && data.symbol)
        : levels > 0
  };
}

function finish(socket, reason) {
  if (finished) return;
  finished = true;
  clearTimeout(timer);
  const results = channels.map((channel) => received.get(channel) || { channel, received: false });
  console.log(JSON.stringify({
    probe: "wallex_socketio_depth_initial_snapshot",
    symbol: SYMBOL,
    socketio_client_version: "2.5.0",
    finish_reason: reason,
    results,
    buy_depth_ok: Boolean(received.get(channels[0])?.valid),
    sell_depth_ok: Boolean(received.get(channels[1])?.valid),
    trade_stream_ok: Boolean(received.get(channels[2])?.valid),
    market_cap_received: Boolean(received.get(channels[3])?.valid)
  }, null, 2));
  socket.close();
  if (!received.get(channels[0])?.valid || !received.get(channels[1])?.valid || !received.get(channels[2])?.valid) process.exitCode = 1;
}

function startSocketProbe() {
const socket = io("https://api.wallex.ir", {
  transports: ["websocket"],
  timeout: 10000,
  reconnection: false
});

socket.on("connect", () => {
  console.log(JSON.stringify({ event: "connected", socket_id: socket.id, at: new Date().toISOString() }));
  for (const channel of channels) {
    socket.emit("subscribe", { channel });
    console.log(JSON.stringify({ event: "subscribed", channel, at: new Date().toISOString() }));
  }
  timer = setTimeout(() => finish(socket, "observation_window_elapsed"), WAIT_MS);
});

socket.on("Broadcaster", (channel, data) => {
  if (!received.has(channel)) return;
  const summary = summarize(channel, data);
  if (!received.get(channel) || (!received.get(channel).valid && summary.valid)) {
    received.set(channel, summary);
    console.log(JSON.stringify({ event: "broadcaster_data", ...summary }));
  }
  if (received.get(channels[0])?.valid && received.get(channels[1])?.valid && received.get(channels[2])?.valid) {
    finish(socket, "both_depth_channels_received");
  }
});

socket.on("connect_error", (error) => {
  console.error(JSON.stringify({
    event: "connect_error",
    message: error?.message || String(error),
    description: error?.description ? String(error.description).slice(0, 600) : null,
    context: error?.context ? String(error.context).slice(0, 600) : null,
    type: error?.type || null,
    code: error?.code || null
  }));
  finish(socket, "connect_error");
});

socket.on("disconnect", (reason) => {
  console.log(JSON.stringify({ event: "disconnect", reason }));
  if (!finished) finish(socket, "disconnected_before_probe_complete");
});

process.on("SIGINT", () => finish(socket, "interrupted"));
}
