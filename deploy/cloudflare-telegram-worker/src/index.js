const API = "https://api.telegram.org";
const GH = "https://api.github.com";
const WORKFLOW = "arbitrage-autonomous-agent.yml";

function keyboard() {
  return {
    keyboard: [
      [{ text: "📊 وضعیت ربات" }, { text: "🔄 اسکن فوری" }],
      [{ text: "🧪 اجرای شبیه‌سازی" }, { text: "📈 وضعیت حالت آزمایشی" }],
      [{ text: "🔒 معامله واقعی (قفل)" }, { text: "🛑 توقف اسکن" }],
      [{ text: "🔃 منوی اصلی" }],
    ],
    resize_keyboard: true,
    one_time_keyboard: false,
    is_persistent: true,
    input_field_placeholder: "یک فرمان انتخاب کنید",
  };
}

async function telegram(env, method, payload) {
  const response = await fetch(`${API}/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(`Telegram API failed: ${response.status}`);
  return data;
}

async function reply(env, chatId, text, menu = true) {
  const payload = { chat_id: chatId, text: String(text).slice(0, 3900), disable_web_page_preview: true };
  if (menu) payload.reply_markup = keyboard();
  await telegram(env, "sendMessage", payload);
}

function ownerAllowed(message, env) {
  const chat = message.chat || {};
  const sender = message.from || {};
  return chat.type === "private"
    && Boolean(env.TELEGRAM_CHAT_ID && env.TELEGRAM_OWNER_USER_ID)
    && String(chat.id) === String(env.TELEGRAM_CHAT_ID)
    && String(sender.id) === String(env.TELEGRAM_OWNER_USER_ID);
}

async function github(env, path, options = {}) {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPOSITORY || !env.GITHUB_REF) {
    throw new Error("تنظیمات اتصال GitHub در Worker کامل نیست.");
  }
  const response = await fetch(`${GH}/repos/${env.GITHUB_REPOSITORY}${path}`, {
    ...options,
    headers: {
      accept: "application/vnd.github+json",
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      "x-github-api-version": "2022-11-28",
      "content-type": "application/json",
      ...(options.headers || {}),
    },
  });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(`GitHub API failed: ${response.status} ${data.message || ""}`);
  return data;
}

async function startScan(env, chatId) {
  await github(env, `/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: env.GITHUB_REF }),
  });
  await reply(env, chatId,
    "✅ فرمان اسکن به GitHub Actions ارسال شد.\nحالت: فقط‌خواندنی و شبیه‌سازی؛ ثبت سفارش واقعی غیرفعال است.\nبرای دیدن نتیجه، «وضعیت ربات» را بزنید.");
}

async function status(env, chatId) {
  const data = await github(env, `/actions/workflows/${WORKFLOW}/runs?branch=${encodeURIComponent(env.GITHUB_REF)}&per_page=5`);
  const runs = data.workflow_runs || [];
  if (!runs.length) {
    await reply(env, chatId, "هنوز اجرای ثبت‌شده‌ای برای اسکنر پیدا نشد. می‌توانید «اسکن فوری» را بزنید.");
    return;
  }
  const labels = { queued: "در صف", requested: "درخواست‌شده", waiting: "در انتظار", in_progress: "در حال اجرا", completed: "پایان‌یافته" };
  const lines = runs.slice(0, 5).map((r, i) =>
    `${i + 1}) ${labels[r.status] || r.status} ${r.conclusion ? "— " + r.conclusion : ""}\n   اجرا: #${r.run_number}`
  );
  await reply(env, chatId,
    "📊 وضعیت اسکنر GitHub Actions\n" + lines.join("\n") +
    "\n\n🔒 معامله واقعی: همیشه غیرفعال");
}

async function stopScans(env, chatId) {
  const data = await github(env, `/actions/workflows/${WORKFLOW}/runs?branch=${encodeURIComponent(env.GITHUB_REF)}&per_page=20`);
  const active = (data.workflow_runs || []).filter(r =>
    ["queued", "requested", "waiting", "in_progress"].includes(r.status)
  );
  if (!active.length) {
    await reply(env, chatId, "اسکن فعالی برای توقف پیدا نشد.");
    return;
  }
  let stopped = 0;
  for (const run of active) {
    await github(env, `/actions/runs/${run.id}/cancel`, { method: "POST" });
    stopped++;
  }
  await reply(env, chatId, `🛑 درخواست توقف برای ${stopped} اجرای فعال اسکن ثبت شد. این کار فقط اجرای GitHub Actions را متوقف می‌کند و هیچ سفارش صرافی را لغو نمی‌کند.`);
}

async function handleUpdate(update, env) {
  const message = update.message || update.edited_message;
  if (!message || !message.text) return;
  const chatId = message.chat && message.chat.id;
  const raw = String(message.text).trim();
  const command = raw.startsWith("/") ? raw.split(/\s+/, 1)[0].toLowerCase().split("@")[0] : raw;

  if (command === "/myid") {
    if (message.chat.type === "private") {
      await reply(env, chatId,
        `شناسه گفت‌وگو: ${chatId}\nشناسه حساب تلگرام: ${message.from.id}\n\nاین فرمان به‌تنهایی دسترسی پنل را فعال نمی‌کند.`, false);
    }
    return;
  }
  if (!ownerAllowed(message, env)) return;

  if (["/start", "/menu", "/help", "🔃 منوی اصلی"].includes(command)) {
    await reply(env, chatId, "پنل کنترل آربیتراژ والکس و نوبیتکس آماده است. همه اسکن‌ها فقط‌خواندنی/شبیه‌سازی هستند.");
  } else if (["/status", "📊 وضعیت ربات"].includes(command)) {
    await status(env, chatId);
  } else if (["/scan", "🔄 اسکن فوری", "🧪 اجرای شبیه‌سازی"].includes(command)) {
    await startScan(env, chatId);
  } else if (command === "📈 وضعیت حالت آزمایشی") {
    await reply(env, chatId, "🧪 حالت شبیه‌سازی اجباری است. هیچ سفارش واقعی ثبت نمی‌شود.");
  } else if (["/stop", "🛑 توقف اسکن"].includes(command)) {
    await stopScans(env, chatId);
  } else if (["🔒 معامله واقعی (قفل)", "/live"].includes(command)) {
    await reply(env, chatId, "🔒 معامله واقعی در کد پروژه قفل است و از طریق تلگرام قابل فعال‌سازی نیست.");
  }
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "POST") return new Response("Telegram webhook is ready", { status: 200 });
    const supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
    if (!env.WEBHOOK_SECRET || supplied !== env.WEBHOOK_SECRET) {
      return new Response("Unauthorized", { status: 401 });
    }
    let update;
    try { update = await request.json(); }
    catch { return new Response("Bad Request", { status: 400 }); }
    ctx.waitUntil(handleUpdate(update, env).catch(async (error) => {
      const message = update.message;
      if (message && message.chat && message.chat.type === "private") {
        try { await reply(env, message.chat.id, `خطا در اجرای فرمان: ${String(error.message || error).slice(0, 300)}`); }
        catch { /* Do not leak credentials or webhook details into logs. */ }
      }
    }));
    return new Response("ok", { status: 200 });
  },
};
