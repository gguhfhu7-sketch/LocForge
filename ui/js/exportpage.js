/* LocForge — exportpage.js: بازسازی و خروجی مستقل برای هر فایل. */

window.ExportPage = (function () {

    let previewReady = false;

    function init() {
        $("exportPreviewButton").addEventListener("click", runPreview);
        $("exportProjectButton").addEventListener("click", saveIntoProject);
        $("exportSaveAsButton").addEventListener("click", saveAsCustom);
    }

    function $(id) { return document.getElementById(id); }

    function renderPage() {
        const has = LF.state.ws.hasProject && !!LF.state.file.id;
        $("exportNoProject").style.display = has ? "none" : "block";
        $("exportBody").style.display = has ? "block" : "none";
        if (!has) return;

        $("exportActiveFile").textContent = LF.state.file.name || "—";
        const file = (LF.state.ws.files || []).find((f) => f.id === LF.state.file.id);
        if (file && file.stats) {
            $("exportActiveFileMeta").textContent =
                toFa(file.stats.total) + " خط | " + toFa(file.stats.translated) +
                " ترجمه‌شده (" + toFa(file.stats.percent) + "٪) | کدگذاری " + file.encoding;
        }
        renderChecks();
        previewReady = false;
        $("exportProjectButton").disabled = true;
        $("exportSaveAsButton").disabled = true;
        $("exportPreviewMeta").textContent = "—";
        $("exportResult").style.display = "none";
    }

    function renderChecks() {
        const box = $("exportChecks");
        const file = (LF.state.ws.files || []).find((f) => f.id === LF.state.file.id);
        const st = file && file.stats ? file.stats : null;
        const segs = LF.state.file.segments || [];
        const phIssues = segs.filter(
            (s) => s.status === "translated" && (s.error || "").includes("Placeholder")
        ).length;

        let html = "";
        const row = (kind, icon, text) =>
            '<div class="export-check ' + kind + '"><span class="ec-icon"><svg><use href="#' + icon + '"/></svg></span>' +
            '<span class="ec-text">' + text + "</span></div>";

        if (!st || !st.total) {
            html += row("bad", "i-alert", "این فایل تحلیل نشده یا خط قابل ترجمه‌ای ندارد.");
        } else {
            html += st.translated > 0
                ? row("ok", "i-check-circle", "ترجمه آماده است: " + toFa(st.translated) + " از " + toFa(st.total) + " خط.")
                : row("bad", "i-alert", "هیچ خطی از این فایل ترجمه نشده است؛ خروجی با صفر ترجمه بی‌معناست.");
            html += st.pending === 0 && st.failed === 0
                ? row("ok", "i-check-circle", "همه خطوط ترجمه شده‌اند (ترجمه کامل).")
                : row("warn", "i-alert", toFa(st.pending) + " خط هنوز ترجمه نشده؛ فقط خطوط ترجمه‌شده در خروجی جایگزین می‌شوند.");
            html += st.failed > 0
                ? row("bad", "i-alert", toFa(st.failed) + " خط ناموفق — قبل از خروجی، ترجمه یا حذف آن‌ها را بررسی کن.")
                : row("ok", "i-check-circle", "هیچ خط ناموفقی وجود ندارد.");
            html += phIssues > 0
                ? row("warn", "i-alert", toFa(phIssues) + " خط هشدار Placeholder دارند؛ در اعتبارسنجی بررسی می‌شوند.")
                : row("ok", "i-check-circle", "Placeholderهای همه خطوط ترجمه‌شده سالم هستند.");
            html += row("ok", "i-shield", "ساختار، کدگذاری و Newline فایل اصلی هنگام بازسازی حفظ می‌شود.");
        }
        box.innerHTML = html;
    }

    async function runPreview() {
        if (!LF.state.file.id) { showWarn("ابتدا یک فایل باز کن."); return; }
        try {
            const res = await callBridge("export_preview");
            if (!res.success) { showError(res.error); return; }
            previewReady = true;
            const s = res.summary;
            $("exportPreview").textContent = res.preview || "—";
            $("exportPreviewMeta").textContent =
                toFa(res.total_output_lines) + " خط خروجی" + (res.truncated ? " (پیش‌نمایش محدود است؛ فایل نهایی کامل ذخیره می‌شود)" : "");
            const okExport = s.changed_lines > 0;
            $("exportProjectButton").disabled = !okExport;
            $("exportSaveAsButton").disabled = !okExport;
            $("exportResult").style.display = "block";
            $("exportResult").innerHTML =
                '<div class="export-stats">' +
                '<div class="stat"><b>' + toFa(res.total_output_lines) + "</b><span>کل خطوط خروجی</span></div>" +
                '<div class="stat"><b>' + toFa(s.changed_lines) + "</b><span>خطوط ترجمه‌شده</span></div>" +
                '<div class="stat"><b>' + escapeHtml(s.encoding || "—") + "</b><span>کدگذاری خروجی</span></div>" +
                "</div>" +
                (s.warnings && s.warnings.length
                    ? '<div class="alert warn" style="display:block">' + escapeHtml(s.warnings.join("؛ ")) + "</div>"
                    : "");
            toast("success", "اعتبارسنجی خروجی موفق بود.");
        } catch (e) { showError(String(e)); }
    }

    async function saveIntoProject() {
        if (!previewReady) { showWarn("ابتدا اعتبارسنجی و پیش‌نمایش را اجرا کن."); return; }
        try {
            const res = await callBridge("ws_export_to_project_dir", LF.state.file.id || "");
            if (!res.success) { showError(res.error); return; }
            const s = res.summary;
            $("exportResult").style.display = "block";
            $("exportResult").insertAdjacentHTML("beforeend",
                '<div class="alert ok" style="display:block">فایل خروجی ذخیره شد: <span class="num">' +
                escapeHtml(s.path) + "</span> (" + toFa(s.changed_lines) + " خط ترجمه‌شده)</div>");
            toast("success", "خروجی «" + LF.state.file.name + "» در پوشه پروژه ذخیره شد.");
            window.Workspace && window.Workspace.refreshFromCore();
        } catch (e) { showError(String(e)); }
    }

    async function saveAsCustom() {
        if (!previewReady) { showWarn("ابتدا اعتبارسنجی و پیش‌نمایش را اجرا کن."); return; }
        try {
            const suggested = (LF.state.file.name || "output.txt").replace(/\.txt$/i, "") + "_translated.txt";
            const pick = await callBridge("choose_output_path", suggested);
            if (!pick.success) { showError(pick.error); return; }
            if (pick.cancelled) return;
            const res = await callBridge("save_output", pick.path);
            if (!res.success) { showError(res.error); return; }
            const s = res.summary;
            $("exportResult").style.display = "block";
            $("exportResult").insertAdjacentHTML("beforeend",
                '<div class="alert ok" style="display:block">فایل خروجی ذخیره شد: <span class="num">' +
                escapeHtml(s.path) + "</span></div>");
            toast("success", "خروجی در مسیر دلخواه ذخیره شد.");
            window.Workspace && window.Workspace.refreshFromCore();
        } catch (e) { showError(String(e)); }
    }

    function resetPreview() {
        previewReady = false;
        $("exportPreview").textContent = "پس از اعتبارسنجی، پیش‌نمایش خروجی اینجا نمایش داده می‌شود.";
        $("exportPreviewMeta").textContent = "—";
        $("exportProjectButton").disabled = true;
        $("exportSaveAsButton").disabled = true;
        $("exportResult").style.display = "none";
    }

    return { init, renderPage, resetPreview };
})();
