#!/usr/bin/env node
"use strict";

const io = require("socket.io-client");

const SYMBOL = (process.env.WALLEX_PROBE_SYMBOL || "USDTTMN").trim().toUpperCase();
const WAIT_MS = Math.max(5000, Math.min(20000, Number(process.env.WALLEX_PROBE_WAIT_MS || 15000)));
const channels = ["buyDepth", "sellDepth", "trade", "marketCap"].map((suffix) => `${SYMBOL}@${suffix}`);
console.log(JSON.stringify({ event: "probe_start", symbol: SYMBOL, wait_ms: WAIT_MS, channels, mode: "public_read_only" }));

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
  await diagnosePollingHandshake(3);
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

function startSocketProbe() {\nconst socket = io("https://api.wallex.ir", {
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

process.on("SIGINT", () => finish(socket, "interrupted"));\n}
