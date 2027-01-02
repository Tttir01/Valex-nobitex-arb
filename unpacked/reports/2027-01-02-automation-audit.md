# ممیزی فنی شاخه Wallex–Nobitex — 2027-01-02

Scope: `fix/wallex-triangle-freshness-paper` فقط؛ Wallex و Nobitex؛ READ-ONLY/PAPER. هیچ سفارش، لغو، انتقال یا Live انجام نشده؛ main و merge تغییر نکرده‌اند.

## مرجع دقیق شاخه و CI
- مقایسه `main...fix/wallex-triangle-freshness-paper`: ahead=400, behind=0؛ merge-base و main برابر `7761e4081b9d8df52bd494520a47a12b2aa6ea65`.
- مقایسه `d95736473a96cc7901cf9bb6498a7cf1da0b17d8...fix/wallex-triangle-freshness-paper`: identical، ahead=0، behind=0. بنابراین SHA دقیق HEAD در زمان ممیزی `d95736473a96cc7901cf9bb6498a7cf1da0b17d8` است.
- Push Validation روی همین SHA: run `53131568166`, job `164529045459`, conclusion success.
- Schedule و workflow_dispatch run مرتبط با همین SHA در پاسخ GitHub خالی بودند؛ اجرای Autonomous Scan روی همین SHA اثبات نشده است.
- Artifact `18398632460`, `python-validation-report`, 272 bytes، expiry 2027-01-15، digest `sha256:c01a30493a76c7c6d77fed68d3feb3bd10c3dc997f322d35f7922b89f22b2215`.

## فعالیت‌های مستقل و شواهد
1. **تثبیت شاخه:** branch search شاخه هدف را برگرداند؛ مقایسه commit مشخص کرد HEAD برابر d9573647 است. آزمون: مقایسه d957...branch برابر identical.
2. **مقایسه با main:** compare نتیجه 400 ahead و 0 behind داد؛ main/merge-base برابر 7761e408 است. اقدام: main دست‌نخورده باقی ماند.
3. **تطبیق اجرای Push با SHA:** `fetch_commit_workflow_runs(event=push)` فقط Python validation run 53131568166 را برای d957 برگرداند. نتیجه: run روی SHA دقیق است.
4. **تفکیک triggerها:** جست‌وجوی schedule و workflow_dispatch برای همان SHA خالی بود. نتیجه: هیچ اسکن خودکاری برای این SHA ادعا نمی‌شود.
5. **بازبینی job steps:** job 164529045459 شامل checkout، Python، secret-presence، نصب وابستگی، read-only auth، compile/tests/imports/REST smoke و artifact upload بود؛ مراحل failure-only به دلیل موفقیت Skip شدند.
6. **تحلیل لاگ تست:** لاگ همان job می‌گوید 310 tests در 6.523s، نتیجه OK (skipped=1). بنابراین یک تست دیتابیس اختیاری اجرا نشده است؛ این عدد با گزارش‌های قبلی 309 متفاوت و مربوط به run جدید است.
7. **بررسی REST smoke:** لاگ برای Wallex BTCUSDT و Nobitex BTCUSDT PASS دارد. این دو endpoint عمومی نمونه‌اند، نه اسکن همه بازارها و نه Bulk/Single exhaustive reconciliation.
8. **بررسی Artifact:** metadata artifact 18398632460 تأیید شد؛ digest و expiry بالا ثبت شدند. فایل حاوی validation report است، نه market scan artifact.
9. **ممیزی Bulk freshness والکس:** `unpacked/live/exchanges.py` در blob `924c67ab...`، gate را با HTTP 200، Cache MISS صریح، سن/elapsed محدود و <=180s پیاده کرده؛ خود docstring تصریح می‌کند این transport/cache age است، نه exchange-side book timestamp. پاسخ cache HIT برای recent trades رد می‌شود.
10. **ممیزی single-exchange freshness:** `unpacked/tests/test_wallex_triangle_freshness.py` در blob `97100ec2...` تست می‌کند هر سه leg تازه باشند، سن 200s رد شود، timestamp unavailable و NaN/Inf رد شوند و پنجره کاندیدا تا hard cap گسترش یابد. لاگ run این تست‌ها را PASS نشان می‌دهد.
11. **ممیزی تفکیک اسکن‌ها:** `arbitrage-autonomous-agent.yml` دو step مجزای cross-exchange و single-exchange دارد؛ `public-market-scan.yml` نیز مسیرهای جداگانه دارد. تست `test_workflow_safety_contract.py` جدایی را پوشش می‌دهد. در این run اجرای خود اسکن‌ها روی SHA دقیق اثبات نشد.
12. **ممیزی Paper ledger:** `triangle_paper_store_postgres.py` الزام دقیقاً سه leg، finite totals، advisory transaction lock مشترک، row lock، replay consistency، collision guard، daily loss و cooldown را اعمال می‌کند؛ درج legها، risk و event در transaction انجام می‌شود.
13. **ممیزی integration test:** `test_triangle_paper_postgres_integration.py` از `SUPABASE_TEST_DB_URL` استفاده می‌کند، سه Filled leg را می‌خواند، replay را بررسی و rollback می‌کند. در اجرای فعلی یک تست اختیاری Skip شده؛ اجرای واقعی این integration با DB مجزا اثبات نشده.
14. **ممیزی Telegram:** `opportunity_notify.py` تمام فرصت‌های واجد شرایط را در متن گزارش می‌آورد، multipart checkpoint را validate و Outbox ناقص را حفظ می‌کند. اگر Telegram پیام را بپذیرد و قبل از checkpoint قطع شود، duplicate ممکن است؛ exactly-once تضمین نشده.
15. **ممیزی Workflow persistence:** `arbitrage-autonomous-agent.yml` cache restore/save و concurrency group را دارد؛ اما cache persistence به‌تنهایی اثبات معادل دفتر پایدار PostgreSQL برای پذیرش Paper نیست. شرط DB-required در scan باید برقرار بماند.
16. **ریسک نگهداری Actions:** لاگ Runner هشدار می‌دهد checkout@v4، setup-python@v5 و upload-artifact@v4 به Node 20 target هستند و روی Node 24 force می‌شوند؛ هشدار non-blocking است اما ارتقای نسخه actionها باید جداگانه ارزیابی شود.

## موانع تحویل
- روی SHA دقیق d957 فقط Python Validation موفق است؛ autonomous cross-exchange scan و دو single-exchange scan روی همین SHA شواهد ندارند.
- یک تست DB در مجموعه 310تایی Skip شده چون `SUPABASE_TEST_DB_URL` در job خالی بوده؛ integration واقعی PostgreSQL روی DB اختصاصی هنوز اثبات نشده. این یک مانع پیکربندی مشخص است، نه شکست تست.
- REST smoke فقط BTCUSDT است؛ پوشش کامل بازار و تطبیق Bulk/Single را ثابت نمی‌کند.
- رکوردهای unresolved تاریخی باید فقط‌خواندنی تطبیق داده شوند؛ retry یا mutation خودکار ممنوع.
- تا رفع موانع، `safe_to_submit=false` حفظ شود.

## ده گام بعدی
1. اجرای Validation روی HEAD بعدی، در صورت تغییر آن.
2. تأیید وجود DSN دیتابیس تست بدون چاپ مقدار secret.
3. اجرای integration Order Journal روی DB جدا.
4. اجرای rollback-only سه-leg PostgreSQL integration.
5. اجرای cross-exchange READ-ONLY/PAPER روی SHA دقیق و ذخیره artifact.
6. اجرای جداگانه Wallex single-exchange scan.
7. اجرای جداگانه Nobitex single-exchange scan.
8. تطبیق Bulk/Single و ثبت تمام فرصت‌های واجد شرایط و ردهای stale/cache-hit.
9. تطبیق unresolved journal records فقط‌خواندنی و اثبات بازیابی بین runnerها.
10. اجرای WebSocket probe و reconciliation تحویل Telegram با شواهد گیرنده.

Disposition: **partial verification only; no release approval**.
