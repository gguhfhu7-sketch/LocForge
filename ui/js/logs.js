/* LocForge — logs.js: گزارش عملیات + فعالیت داشبورد. */

window.Logs = (function () {

    let filter = "all";

    function init() {
        $("refreshLogsButton").addEventListener("click", loadLogs);
        $("clearLogsButton").addEventListener("click", clearLogs);
        document.querySelectorAll("#logFilterChips .chip").forEach((chip) => {
            chip.addEventListener("click", () => {
                document.querySelectorAll("#logFilterChips .chip").forEach((c) => c.classList.remove("active"));
                chip.classList.add("active");
                filter = chip.dataset.logfilter;
                loadLogs();
            });
        });
    }

    function $(id) { return document.getElementById(id); }

    async function loadLogs() {
        try {
            const [logRes, pathRes] = await Promise.all([callBridge("get_logs"), callBridge("get_log_path")]);
            if (!logRes.success) { showError(logRes.error); return; }
            if (pathRes.success) $("logFilePath").textContent = pathRes.path;

            const view = $("logView");
            let logs = logRes.logs || [];
            if (filter !== "all") {
                // LF-BUG-018: the old line repeated the same condition twice
                // (l.level === filter || (filter === "WARNING" && ...)).
                logs = logs.filter((l) => l.level === filter);
            }
            if (!logs.length) {
                view.innerHTML = '<div class="empty">رویدادی در این دسته ثبت نشده است.</div>';
                return;
            }
            view.innerHTML = logs.map((l) =>
                '<div class="log-row">' +
                '<span class="lt num">' + escapeHtml(l.date + " " + l.time) + "</span>" +
                '<span class="lv ' + l.level + '">' + l.level + "</span>" +
                '<span class="lv" style="width:auto; min-width:0; font-weight:400; color:var(--muted)">' + escapeHtml(l.source || "") + "</span>" +
                '<span class="lm">' + escapeHtml(l.message) + "</span>" +
                "</div>"
            ).join("");
        } catch (e) { showError(String(e)); }
    }

    async function clearLogs() {
        const sure = await confirmDialog({
            title: "پاک کردن گزارش‌ها",
            subtitle: "فقط حافظه زنده پاک می‌شود.",
            text: "فهرست رویدادهای نمایش‌داده‌شده پاک شود؟ فایل کامل لاگ در data/logs باقی می‌ماند.",
            yesLabel: "پاک کن",
            icon: "blue",
        });
        if (!sure) return;
        try {
            const res = await callBridge("clear_logs");
            if (!res.success) { showError(res.error); return; }
            loadLogs();
            toast("success", "گزارش‌ها پاک شد.");
        } catch (e) { showError(String(e)); }
    }

    /* ردیف‌های داشبورد */
    async function recentForDashboard(n) {
        try {
            const res = await callBridge("get_logs");
            if (!res.success) return null;
            // LF-BUG-030: get_logs already returns NEWEST-first; the old
            // reverse-then-slice flipped that into the OLDEST n entries,
            // so «فعالیت‌های اخیر» showed stale startup noise.
            const logs = (res.logs || []).slice(0, n);
            if (!logs.length) return '<div class="empty">فعالیتی ثبت نشده است.</div>';
            return logs.map((l) => {
                const dot = l.level === "ERROR" ? "error" : (l.level === "WARNING" ? "warning" : "info");
                return '<div class="activity-row">' +
                    '<span class="a-dot ' + dot + '"></span>' +
                    '<span class="a-text">' + escapeHtml(l.message) + "</span>" +
                    '<span class="a-time num">' + escapeHtml(l.time) + "</span>" +
                    "</div>";
            }).join("");
        } catch (e) { return null; }
    }

    /* لاگ زنده (سیگنال operationLog) */
    function appendLive(level, message) {
        // اگر صفحه لاگ باز است، ردیف جدید را بالای فهرست اضافه کن
        if (LF.state.currentPage === "logs") {
            const view = $("logView");
            if (view && !view.querySelector(".empty")) {
                const time = new Date().toTimeString().slice(0, 8);
                view.insertAdjacentHTML("afterbegin",
                    '<div class="log-row">' +
                    '<span class="lt num">' + time + "</span>" +
                    '<span class="lv ' + level.toUpperCase() + '">' + level.toUpperCase() + "</span>" +
                    '<span class="lv" style="width:auto; min-width:0; font-weight:400; color:var(--muted)">runtime</span>' +
                    '<span class="lm">' + escapeHtml(message) + "</span>" +
                    "</div>");
                while (view.children.length > 220) view.removeChild(view.lastChild);
            }
        }
    }

    return { init, loadLogs, recentForDashboard, appendLive };
})();
