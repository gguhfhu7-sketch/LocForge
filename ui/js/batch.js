/* LocForge — batch.js: صفحه ترجمه گروهی؛ فقط فایل فعال. */

window.Batch = (function () {

    let lastRunInfo = null;
    let watchdogTimer = null;
    // آخرین وضعیت pill؛ تا رندر مجدد صفحه، پیام پایانی اجرا را پاک نکند
    let lastPill = null;
    // «قطع‌کن» پایان: اولین منبعی که پایان را اعلام کند برنده است؛ منبع دوم
    // (سیگنال یا watchdog) نادیده گرفته می‌شود تا دو پیام پایانی با اعداد
    // متفاوت روی هم نوشته نشود — ریشه‌ی «۴۰ موفق، ۸۰ ناموفق» کنار آمار فایل.
    let finishLatch = false;
    // از لحظه‌ای که هسته «در حال اجرا نیست» را گفت چه مدت گذشته؛ پایان بدون
    // summary/error فقط بعد از مهلت دیده می‌شود تا پیام واقعی فرصت برسد
    let coreIdleSince = null;

    function init() {
        $("batchStartButton").addEventListener("click", startRun);
        $("batchCancelButton").addEventListener("click", cancelRun);
        $("batchRetryButton").addEventListener("click", retryFailed);
    }

    function $(id) { return document.getElementById(id); }

    /* --------------------------------------- watchdog (بیمه سیگنال‌ها) */
    /* سیگنال‌های هسته مسیر اصلی خبررسانی‌اند؛ این تایمر فقط بیمه است تا اگر
       سیگنالی گم شد، رابط کاربری هیچ‌وقت در «در حال ترجمه...» قفل نماند. */
    function startWatchdog() {
        stopWatchdog();
        coreIdleSince = null;
        watchdogTimer = setInterval(async () => {
            if (!LF.state.aiRunning) { stopWatchdog(); return; }
            try {
                const st = await callBridge("get_ai_run_state");
                if (!st.success) return;
                if (st.running) {
                    coreIdleSince = null;
                    // پیشرفت زنده با مقیاس «این اجرا» (done/total همان اجرا)؛
                    // آمار کل فایل فقط برای اعداد جعبه‌ها است — نوار درصد
                    // هرگز نباید بین دو مقیاس مختلف بپرد.
                    if (st.progress) {
                        renderRunProgress(st.progress.done, st.progress.total);
                    }
                    const statRes = await callBridge("get_translation_statistics");
                    if (statRes.success) {
                        Editor && Editor.updateStatsView(statRes.statistics);
                        renderStats();
                        renderMeta();
                    }
                    return;
                }
                // هسته دیگر در حال اجرا نیست؛ اما پایان واقعی یا summary دارد
                // یا خطا دارد. اگر هنوز هیچ‌کدام نرسیده (پیام در راه است)،
                // همین حالا «تمام شد» را با اعداد خالی رندر نکن — چند صد
                // میلی‌ثانیه دیگر صبر کن؛ فقط بعد از مهلت، پایان محتاطانه.
                if (st.finished_summary || st.last_error) {
                    finishRun(st);
                    return;
                }
                if (!coreIdleSince) coreIdleSince = Date.now();
                if (Date.now() - coreIdleSince > 4000) finishRun(st);
            } catch (e) { /* نگه‌داشتن تایمر؛ تلاش بعدی */ }
        }, 1200);
    }

    function stopWatchdog() {
        if (watchdogTimer) { clearInterval(watchdogTimer); watchdogTimer = null; }
    }

    /* ------------------------------------------- پایان با قطع‌کن واحد */
    function finishRun(st) {
        // اگر سیگنال زودتر رسید و finishFromCore اجرا شده، دعوت دوم نادیده
        // می‌ماند؛ اگر watchdog زودتر رسید، سیگنال دیرهنگام هم نادیده است.
        if (finishLatch || !LF.state.aiRunning) return;
        finishLatch = true;
        stopWatchdog();
        finishFromCore(st || {});
    }

    async function finishFromCore(st) {
        LF.state.aiRunning = false;
        setButtons(false);
        Editor && Editor.setAiButtons(false);
        const segRes = await callBridge("get_segments");
        const statRes = await callBridge("get_translation_statistics");
        if (segRes.success) {
            Editor && Editor.setSegments(segRes.segments, statRes.success ? statRes.statistics : null);
        }
        if (statRes.success) {
            LF.state.statistics = statRes.statistics;
        }
        const summary = st.finished_summary || {};
        // اولویت با summary واقعی است؛ last_error فقط وقتی summary نداریم
        // (خطای مهلک) معتبر است — وگرنه خطای کهنه‌ی اجرای قبلی می‌تواند
        // اجرای موفقِ فعلی را «ناموفق» نشان بدهد در حالی که فایل کاملاً
        // ترجمه شده است.
        const hasSummary = !!st.finished_summary;
        lastRunInfo = summary;
        renderStats();
        renderMeta();

        // نوار درصد و عدد درصد: همیشه مقیاس «کل فایل» در حالت سکون — یک
        // مقیاس واحد، بدون پرش بین مقیاس اجرا و مقیاس فایل.
        const stats = LF.state.statistics;
        const filePercent = stats.total ? Math.round((stats.translated / stats.total) * 100) : 0;
        $("batchProgressBar").style.width = filePercent + "%";
        $("batchPercent").textContent = toFa(filePercent) + "٪";
        $("aiProgressBar").style.width = filePercent + "%";

        // متن نوار: وضعیت فایل + جمع‌بندی صادقانه این اجرا (اگر summary هست)
        let runNote = "";
        if (hasSummary) {
            const parts = [toFa(summary.succeeded || 0) + " موفق", toFa(summary.failed || 0) + " ناموفق"];
            if (summary.unprocessed) parts.push(toFa(summary.unprocessed) + " خط پردازش‌نشده");
            runNote = " — این اجرا: " + parts.join("، ") +
                " از " + toFa(summary.total || 0) + " خط";
        }
        $("batchProgressText").textContent =
            toFa(stats.translated || 0) + " از " + toFa(stats.total || 0) +
            " خط فایل ترجمه شد (" + toFa(filePercent) + "٪)" + runNote + ".";

        // همگام‌سازی ویجت‌های AI داخل ویرایشگر
        const editorPill = $("aiStatusPill");
        const elog = $("batchLog");
        if (elog) { elog.style.display = "block"; }

        if (!hasSummary && st.last_error) {
            editorPill.className = "status-pill error";
            editorPill.textContent = "خطا";
            setPill("error", "خطای اجرا");
            appendLog("error", st.last_error);
            showError("ترجمه گروهی ناموفق بود: " + st.last_error);
        } else if (summary.cancelled) {
            editorPill.className = "status-pill warn";
            editorPill.textContent = "لغو شد";
            setPill("warn", "لغو شد");
            appendLog("warning", "عملیات لغو شد: " + toFa(summary.succeeded || 0) + " موفق، "
                + toFa(summary.failed || 0) + " ناموفق" + cancelUnprocessedNote(summary) + ".");
            toast("warning", "ترجمه لغو شد؛ " + toFa(summary.succeeded || 0) + " خط ترجمه‌شده ذخیره ماند.");
        } else if (hasSummary) {
            const kind = summary.failed ? "warn" : "done";
            editorPill.className = kind === "warn" ? "status-pill warn" : "status-pill done";
            editorPill.textContent = summary.failed
                ? "تمام شد با " + toFa(summary.failed) + " خطا" : "تمام شد";
            setPill(kind, summary.failed ? "تمام شد با " + toFa(summary.failed) + " خطا" : "تمام شد");
            appendLog(summary.failed ? "warning" : "ok",
                "پایان عملیات: " + toFa(summary.succeeded || 0) + " موفق، "
                + toFa(summary.failed || 0) + " ناموفق از " + toFa(summary.total || 0) + " خط"
                + (summary.unprocessed ? " — " + toFa(summary.unprocessed) + " خط پردازش نشد" : "") + ".");
            toast(summary.failed ? "warning" : "success",
                "ترجمه گروهی تمام شد: " + toFa(summary.succeeded || 0) + " موفق، "
                + toFa(summary.failed || 0) + " ناموفق"
                + (summary.unprocessed ? "؛ " + toFa(summary.unprocessed) + " خط پردازش نشد" : "") + ".");
        } else {
            // بدون summary و بدون خطا (مهلت گذشت): آمار فایل حرف آخر را می‌زند
            editorPill.className = "status-pill done";
            editorPill.textContent = "تمام شد";
            setPill("done", "تمام شد");
            appendLog("ok", "پایان عملیات بر اساس آمار فایل: " + toFa(stats.translated || 0)
                + " موفق، " + toFa(stats.failed || 0) + " ناموفق.");
        }
        window.Workspace && window.Workspace.refreshFromCore();
    }

    function cancelUnprocessedNote(summary) {
        return summary.unprocessed ? "، " + toFa(summary.unprocessed) + " خط پردازش نشد" : "";
    }

    async function startRun() {
        if (!LF.state.ws.hasProject) { showWarn("ابتدا یک پروژه باز کن."); return; }
        if (!LF.state.file.id) { showWarn("ابتدا یک فایل را باز کن."); return; }
        if (LF.state.aiRunning) { showWarn("یک عملیات ترجمه در حال اجراست."); return; }
        // Audited race (§7.6): aiRunning used to be set AFTER the await.
        // A worker that fails instantly (bad config, provider error before
        // the first batch) emitted aiFinished/aiFailed BEFORE this
        // continuation ran, finishRun() hit its !aiRunning guard and the
        // failure was silently dropped — the UI kept showing «آماده» while
        // nothing worked. Claim the running state FIRST (rollback on
        // failure) so an early finish is always handled.
        LF.state.aiRunning = true;
        finishLatch = false;
        coreIdleSince = null;
        try {
            const res = await callBridge("start_ai_translation");
            if (!res.success) {
                LF.state.aiRunning = false;
                finishLatch = false;
                showError(res.error);
                return;
            }
            if (res.nothing_to_do) {
                LF.state.aiRunning = false;
                finishLatch = false;
                showOk("خط ترجمه‌نشده‌ای در این فایل وجود ندارد.");
                return;
            }
            setButtons(true);
            setPill("warn", "در حال اجرا");
            const log = $("batchReportLog");
            log.innerHTML = "";
            appendLog("info", "عملیات شروع شد برای فایل «" + LF.state.file.name + "» با " + toFa(res.count) + " خط.");
            Editor && Editor.setAiButtons(true);
            Editor && Editor.renderSwitchers();
            startWatchdog();
        } catch (e) {
            LF.state.aiRunning = false;
            finishLatch = false;
            showError(String(e));
        }
    }

    function startFromEditor() { navigate("batch"); setTimeout(startRun, 150); }

    async function cancelRun() {
        try {
            const res = await callBridge("cancel_ai_translation");
            if (!res.success) { showError(res.error); return; }
            setPill("warn", "در حال لغو...");
            appendLog("warning", "درخواست لغو ثبت شد؛ پس از پایان بچ جاری متوقف می‌شود.");
        } catch (e) { showError(String(e)); }
    }

    async function retryFailed() {
        if (LF.state.aiRunning) { showWarn("یک عملیات در حال اجراست."); return; }
        // failed segments are re-included automatically by the core (status
        // reset happens inside start_ai_translation).
        startRun();
    }

    function setButtons(running) {
        $("batchStartButton").disabled = running;
        $("batchCancelButton").disabled = !running;
        $("batchRetryButton").disabled = running;
        if (running) $("batchRetryButton").disabled = true;
        else $("batchRetryButton").disabled = !failedCount();
    }

    function failedCount() {
        const st = LF.state.statistics;
        return st && st.failed ? st.failed : 0;
    }

    function setPill(kind, text) {
        const pill = $("batchStatePill");
        pill.className = "status-pill " + (kind || "");
        pill.textContent = text;
        lastPill = { kind: kind || "", text: text };
    }

    function appendLog(kind, message) {
        const log = $("batchReportLog");
        log.insertAdjacentHTML("beforeend", '<div class="' + kind + '">' + escapeHtml(message) + "</div>");
        log.scrollTop = log.scrollHeight;
    }

    function onProgress(done, total) {
        renderRunProgress(done, total);
    }

    /* پیشرفت «این اجرا»: نوار درصد + متن + pill. فقط این مقیاس واحد
       (done/total اجرای جاری) روی نوار می‌نشیند؛ آمار کل فایل جای دیگری است. */
    function renderRunProgress(done, total) {
        const percent = total ? Math.min(100, Math.round(done / total * 100)) : 0;
        $("batchProgressBar").style.width = percent + "%";
        $("batchPercent").textContent = toFa(percent) + "٪";
        $("batchProgressText").textContent =
            toFa(done) + " از " + toFa(total) + " خط پردازش شد (" + toFa(percent) + "٪).";
        setPill("warn", "در حال اجرا " + toFa(percent) + "٪");
    }

    function onBatchStarted(idx, total, ids) {
        $("batchBatchesInfo").textContent = "بچ " + toFa(idx) + " از " + toFa(total) + " در حال پردازش";
        appendLog("info", "بچ " + toFa(idx) + " از " + toFa(total) + " (" + toFa(ids.length) + " خط) ارسال شد.");
    }

    function onBatchDone(idx, total) {
        appendLog("ok", "بچ " + toFa(idx) + " از " + toFa(total) + " با موفقیت تمام شد.");
    }

    function onSegmentResult(id, translated, error) {
        if (error) {
            appendLog("error", "خط " + toFa(id) + " ناموفق: " + error);
        }
    }

    function onRunFinished(st) {
        // از مسیر سیگنال؛ قطع‌کن جلوی دوباره‌کاری با watchdog را می‌گیرد
        finishRun(st || {});
    }

    function renderStats() {
        const st = LF.state.statistics;
        $("batchTotal").textContent = toFa(st.total || 0);
        $("batchDone").textContent = toFa(st.translated || 0);
        $("batchFailed").textContent = toFa(st.failed || 0);
        // درصد/نوار در حین اجرا متعلق به مقیاس «این اجرا» است (onProgress/
        // watchdog) و نباید با درصد کل فایل رقابت کند؛ فقط در حالت سکون
        // درصد کل فایل را نشان می‌دهیم.
        if (!LF.state.aiRunning) {
            const percent = st.total ? Math.round((st.translated / st.total) * 100) : 0;
            $("batchPercent").textContent = toFa(percent) + "٪";
            $("batchProgressBar").style.width = percent + "%";
        }
        $("batchRetryButton").disabled = !failedCount() || LF.state.aiRunning;
    }

    /* خط بالای صفحه (فایل فعال): از آمار «زنده» فایل — نه از stats
       احتمالاً کهنه‌ی workspace؛ هر دو با هم هم‌قد می‌شوند و متناقض
       «۳۲۸ قابل ترجمه / ۴۸۱ در انتظار» دیگر رندر نمی‌شود. */
    function renderMeta() {
        const st = LF.state.statistics;
        const file = (LF.state.ws.files || []).find((f) => f.id === LF.state.file.id);
        const fs = (st && st.total) ? st : (file && file.stats);
        if (fs) {
            $("batchActiveFileMeta").textContent =
                toFa(fs.total || 0) + " خط قابل ترجمه | " +
                toFa(fs.translated || 0) + " ترجمه‌شده | " +
                toFa(fs.pending || 0) + " در انتظار | " +
                toFa(fs.failed || 0) + " ناموفق";
        }
    }

    function renderPage() {
        const has = LF.state.ws.hasProject && !!LF.state.file.id;
        $("batchNoProject").style.display = has ? "none" : "block";
        $("batchBody").style.display = has ? "block" : "none";
        if (!has) return;

        $("batchActiveFile").textContent = LF.state.file.name || "—";
        $("batchBatchesInfo").textContent = "—";
        renderStats();
        renderMeta();
        setButtons(LF.state.aiRunning);
        // پیام پایانی آخرین اجرا (تمام شد / لغو شد / خطا) با رندر مجدد صفحه
        // پاک نمی‌شود؛ فقط وقتی اجرایی در جریان نیست و پیامی نداریم «آماده» بگذار
        if (LF.state.aiRunning) {
            setPill("warn", "در حال اجرا");
        } else if (!lastPill || lastPill.kind === "ready") {
            setPill("ready", "آماده");
        }
        updateKeyBadge();
    }

    async function updateKeyBadge() {
        try {
            const res = await callBridge("get_ai_settings");
            if (!res.success) return;
            const has = res.has_key || {};
            const previews = res.key_preview || {};
            const provider = (res.current && res.current.provider) || "openai";
            const ok = has && has[provider];
            const preview = (previews && previews[provider]) || "";
            const badge = $("batchKeyBadge");
            badge.className = "badge " + (ok ? "green" : "orange");
            badge.textContent = ok
                ? (preview ? "کلید API ثبت شده (" + preview + ")" : "کلید API ثبت شده")
                : "کلید API ثبت نشده — از بخش هوش مصنوعی";
        } catch (e) { /* noop */ }
    }

    return { init, startRun, startFromEditor, cancelRun, renderPage, startWatchdog,
        onProgress, onBatchStarted, onBatchDone, onSegmentResult, onRunFinished };
})();
