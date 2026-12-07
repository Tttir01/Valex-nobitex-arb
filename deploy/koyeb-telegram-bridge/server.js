import http from "node:http";

const PORT = Number(process.env.PORT || 8000);
const API = "https://api.telegram.org";
const GH = "https://api.github.com";
const WORKFLOW = "arbitrage-autonomous-agent.yml";
const REPO = process.env.GITHUB_REPOSITORY || "Tttir01/Valex-nobitex-arb";
const REF = process.env.GITHUB_REF || "main";
const MAX_BODY = 1024 * 1024;

function keyboard() {
  return {
    keyboard: [
      [{ text: "📊 وضعیت ربات" }, { text: "🔄 اسکن فوری" }],
      [{ text: "🧪 اجرای شبیه‌سازی" }, { text: "📈 وضعیت حالت آزمایشی" }],
      [{ text: "💰 کیف پول والکس" }, { text: "💰 کیف پول نوبیتکس" }],
      [{ text: "📊 گزارش هر دو کیف پول" }, { text: "📋 سفارش‌های باز" }],
      [{ text: "🔐 راهنما و امنیت" }],
      [{ text: "🔒 معامله واقعی (قفل)" }, { text: "🛑 توقف اسکن" }],
      [{ text: "🔃 منوی اصلی" }],
    ],
    resize_keyboard: true,
    one_time_keyboard: false,
    is_persistent: true,
    input_field_placeholder: "یک فرمان انتخاب کنید",
  };
}

async function telegram(method, payload) {
  const token = process.env.TELEGRAM_BOT_TOKEN;
  if (!token) throw new Error("TELEGRAM_BOT_TOKEN تنظیم نشده است.");
  const response = await fetch(`${API}/bot${token}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(15000),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.ok) throw new Error(`Telegram API error: ${response.status}`);
  return data;
}

async function reply(chatId, message, menu = true) {
  // Telegram rejects messages above 4096 characters. Split long reports instead
  // of silently truncating them; attach the keyboard only to the final chunk.
  const text = String(message);
  const chunks = [];
  for (let offset = 0; offset < text.length; offset += 3900) {
    chunks.push(text.slice(offset, offset + 3900));
  }
  if (!chunks.length) chunks.push(" ");
  for (let i = 0; i < chunks.length; i++) {
    const payload = {
      chat_id: chatId,
      text: chunks[i],
      disable_web_page_preview: true,
    };
    if (menu && i === chunks.length - 1) payload.reply_markup = keyboard();
    await telegram("sendMessage", payload);
  }
}

function ownerAllowed(message) {
  const chat = message.chat || {};
  const sender = message.from || {};
  return chat.type === "private"
    && Boolean(process.env.TELEGRAM_CHAT_ID && process.env.TELEGRAM_OWNER_USER_ID)
    && String(chat.id) === String(process.env.TELEGRAM_CHAT_ID)
    && String(sender.id) === String(process.env.TELEGRAM_OWNER_USER_ID);
}

async function github(path, options = {}) {
  const token = process.env.GITHUB_TOKEN;
  if (!token) throw new Error("GITHUB_TOKEN تنظیم نشده است.");
  const response = await fetch(`${GH}/repos/${REPO}${path}`, {
    ...options,
    headers: {
      accept: "application/vnd.github+json",
      authorization: `Bearer ${token}`,
      "x-github-api-version": "2022-11-28",
      "content-type": "application/json",
      ...(options.headers || {}),
    },
    signal: AbortSignal.timeout(20000),
  });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(`GitHub API error: ${response.status} ${data.message || ""}`);
  return data;
}

async function dispatchScanner(chatId, label) {
  await github(`/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: REF }),
  });
  await reply(chatId,
    `✅ ${label} به GitHub Actions ارسال شد.\nحالت اجرا: PAPER + داده بازار و کیف پول زنده (فقط‌خواندنی).\nثبت، لغو سفارش و انتقال وجه واقعی غیرفعال است.\nبرای مشاهده نتیجه، «وضعیت ربات» را بزنید.`);
}

async function startScan(chatId) {
  return dispatchScanner(chatId, "فرمان اسکن فوری");
}

async function startPaperSimulation(chatId) {
  return dispatchScanner(chatId, "اجرای شبیه‌سازی کاغذی");
}

async function requestWalletReport(chatId, exchange) {
  await github("/actions/workflows/telegram-wallet-report.yml/dispatches", {
    method: "POST",
    body: JSON.stringify({ ref: REF, inputs: { exchange } }),
  });
  const names = { wallex: "والکس", nobitex: "نوبیتکس", both: "والکس و نوبیتکس" };
  await reply(chatId,
    `⏳ درخواست گزارش ${names[exchange] || "سفارش‌های باز"} ثبت شد.\nگزارش پس از خواندن امن API مستقیماً در همین گفت‌وگو ارسال می‌شود.\nحالت: فقط‌خواندنی؛ ثبت و لغو سفارش و انتقال وجه غیرفعال.`);
}

async function status(chatId) {
  const data = await github(`/actions/workflows/${WORKFLOW}/runs?branch=${encodeURIComponent(REF)}&per_page=5`);
  const runs = data.workflow_runs || [];
  if (!runs.length) {
    await reply(chatId, "هنوز اجرای ثبت‌شده‌ای برای اسکنر پیدا نشد. می‌توانید «اسکن فوری» را بزنید.");
    return;
  }
  const labels = { queued: "در صف", requested: "درخواست‌شده", waiting: "در انتظار", in_progress: "در حال اجرا", completed: "پایان‌یافته" };
  const lines = runs.map((run, i) =>
    `${i + 1}) ${labels[run.status] || run.status} ${run.conclusion ? "— " + run.conclusion : ""}\n   اجرا: #${run.run_number}`
  );
  await reply(chatId, "📊 وضعیت اسکنر GitHub Actions\n" + lines.join("\n") + "\n\n🔒 معامله واقعی: همیشه غیرفعال");
}

async function stopScans(chatId) {
  const data = await github(`/actions/workflows/${WORKFLOW}/runs?branch=${encodeURIComponent(REF)}&per_page=20`);
  const active = (data.workflow_runs || []).filter(run =>
    ["queued", "requested", "waiting", "in_progress"].includes(run.status)
  );
  if (!active.length) {
    await reply(chatId, "اسکن فعالی برای توقف پیدا نشد.");
    return;
  }
  for (const run of active) {
    await github(`/actions/runs/${run.id}/cancel`, { method: "POST" });
  }
  await reply(chatId, `🛑 درخواست توقف برای ${active.length} اجرای فعال اسکن ثبت شد. این کار فقط اجرای GitHub Actions را متوقف می‌کند و هیچ سفارش صرافی را لغو نمی‌کند.`);
}

async function handleUpdate(update) {
  const message = update.message || update.edited_message;
  if (!message || !message.text || !message.chat) return;
  const chatId = message.chat.id;
  const raw = String(message.text).trim();
  const command = raw.startsWith("/") ? raw.split(/\s+/, 1)[0].toLowerCase().split("@")[0] : raw;

  if (command === "/myid") {
    if (message.chat.type === "private") {
      await reply(chatId, `شناسه گفت‌وگو: ${chatId}\nشناسه حساب تلگرام: ${message.from.id}\n\nبرای فعال‌سازی پنل، این دو شناسه باید در تنظیمات محرمانه سرویس ثبت شوند.`, false);
    }
    return;
  }
  if (!ownerAllowed(message)) return;

  if (["/start", "/menu", "/help", "🔃 منوی اصلی"].includes(command)) {
    await reply(chatId, "پنل کنترل آربیتراژ والکس و نوبیتکس آماده است. همه اسکن‌ها فقط‌خواندنی/شبیه‌سازی هستند.");
  } else if (["/status", "📊 وضعیت ربات"].includes(command)) {
    await status(chatId);
  } else if (["/scan", "🔄 اسکن فوری"].includes(command)) {
    await startScan(chatId);
  } else if (["🧪 اجرای شبیه‌سازی", "/paper"].includes(command)) {
    await startPaperSimulation(chatId);
  } else if (command === "💰 کیف پول والکس") {
    await requestWalletReport(chatId, "wallex");
  } else if (command === "💰 کیف پول نوبیتکس") {
    await requestWalletReport(chatId, "nobitex");
  } else if (command === "📊 گزارش هر دو کیف پول") {
    await requestWalletReport(chatId, "both");
  } else if (command === "📋 سفارش‌های باز") {
    await requestWalletReport(chatId, "orders");
  } else if (command === "🔐 راهنما و امنیت") {
    await reply(chatId, "🔐 راهنمای پنل\n• کیف پول‌ها: فقط دریافت موجودی آزاد و مسدود\n• سفارش‌های باز: فقط مشاهده؛ لغو سفارش ممکن نیست\n• اسکن و شبیه‌سازی: بدون ثبت سفارش واقعی\n• معامله واقعی: قفل و غیرفعال\n• کلیدهای API و توکن‌ها را برای هیچ‌کس ارسال نکنید.");
  } else if (command === "📈 وضعیت حالت آزمایشی") {
    await reply(chatId, "🧪 حالت شبیه‌سازی اجباری است. هیچ سفارش واقعی ثبت نمی‌شود.");
  } else if (["/stop", "🛑 توقف اسکن"].includes(command)) {
    await stopScans(chatId);
  } else if (["🔒 معامله واقعی (قفل)", "/live"].includes(command)) {
    await reply(chatId, "🔒 معامله واقعی در کد پروژه قفل است و از طریق تلگرام قابل فعال‌سازی نیست.");
  }
}

async function readBody(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY) throw new Error("Request body too large");
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString("utf8");
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || "/", "http://localhost");
  if (req.method === "GET" && (url.pathname === "/" || url.pathname === "/health")) {
    res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ ok: true, service: "valex-nobitex-telegram-bridge" }));
    return;
  }
  if (req.method !== "POST" || url.pathname !== "/telegram/webhook") {
    res.writeHead(404); res.end("Not Found"); return;
  }
  const expected = process.env.WEBHOOK_SECRET || "";
  const supplied = req.headers["x-telegram-bot-api-secret-token"] || "";
  if (!expected || supplied !== expected) {
    res.writeHead(401); res.end("Unauthorized"); return;
  }
  let update;
  try {
    update = JSON.parse(await readBody(req));
  } catch {
    res.writeHead(400); res.end("Bad Request"); return;
  }
  // Acknowledge Telegram quickly; process the update asynchronously afterwards.
  res.writeHead(200, { "content-type": "text/plain" });
  res.end("ok");
  void handleUpdate(update).catch(async (error) => {
    const message = update && update.message;
    if (message && message.chat && message.chat.type === "private") {
      try { await reply(message.chat.id, `خطا در اجرای فرمان: ${String(error.message || error).slice(0, 250)}`); }
      catch { /* Avoid exposing credentials in logs or chat. */ }
    }
    console.error("Update processing failed:", String(error.message || error));
  });
});

async function wallexSocketDiagnostic() {
  const base = "https://api.wallex.ir";
  try {
    const rest = await fetch(base + "/v2/depth/all", { signal: AbortSignal.timeout(8000) });
    console.log("WALLEX_DIAG rest_status=" + rest.status);
  } catch (error) {
    console.log("WALLEX_DIAG rest_error=" + String(error?.name || "Error"));
  }
  try {
    const polling = await fetch(base + "/socket.io/?EIO=3&transport=polling&t=renderprobe", {
      signal: AbortSignal.timeout(8000),
    });
    const body = (await polling.text()).slice(0, 100).replace(/[\\r\\n]/g, " ");
    console.log("WALLEX_DIAG polling_status=" + polling.status + " body=" + body);
  } catch (error) {
    console.log("WALLEX_DIAG polling_error=" + String(error?.name || "Error"));
  }
  if (typeof WebSocket !== "undefined") {
    await new Promise((resolve) => {
      let finished = false;
      const done = (label) => {
        if (finished) return;
        finished = true;
        console.log("WALLEX_DIAG websocket=" + label);
        try { ws.close(); } catch {}
        resolve();
      };
      const timer = setTimeout(() => done("timeout"), 7000);
      let ws;
      try {
        ws = new WebSocket("wss://api.wallex.ir/socket.io/?transport=websocket&EIO=3");
        ws.addEventListener("open", () => { clearTimeout(timer); done("open"); });
        ws.addEventListener("error", () => { clearTimeout(timer); done("error"); });
        ws.addEventListener("close", (event) => {
          clearTimeout(timer);
          done("closed_" + event.code);
        });
      } catch {
        clearTimeout(timer);
        done("constructor_error");
      }
    });
  } else {
    console.log("WALLEX_DIAG websocket=unavailable_in_node_runtime");
  }
}

server.listen(PORT, "0.0.0.0", async () => {
  console.log(`Telegram bridge listening on port ${PORT}`);\n  void wallexSocketDiagnostic();
  const webhookUrl = process.env.TELEGRAM_WEBHOOK_URL;
  if (webhookUrl && process.env.TELEGRAM_BOT_TOKEN && process.env.WEBHOOK_SECRET) {
    try {
      const result = await telegram("setWebhook", {
        url: webhookUrl,
        secret_token: process.env.WEBHOOK_SECRET,
        allowed_updates: ["message", "edited_message"],
        drop_pending_updates: false,
      });
      console.log("Telegram webhook registration:", result.ok ? "ok" : "failed");
    } catch (error) {
      console.error("Telegram webhook registration failed:", String(error.message || error));
    }
  } else {
    console.log("Webhook registration skipped: set TELEGRAM_WEBHOOK_URL and required secrets.");
  }
});
