/* LocForge — workspace.js: داشبورد + صفحه فایل‌ها + اعمال وضعیت فضای کاری. */

window.Workspace = (function () {

    let fileSearchQuery = "";
    let fileFilter = "all";

    function init() {
        $("addFilesButton").addEventListener("click", addFiles);
        // جست‌وجوی فایل‌ها هم با تاخیر کوتاه؛ رندر برای هر کلید لازم نیست
        let searchTimer = null;
        $("fileSearchInput").addEventListener("input", (e) => {
            fileSearchQuery = e.target.value.trim().toLowerCase();
            clearTimeout(searchTimer);
            searchTimer = setTimeout(renderFilesPage, 180);
        });
        document.querySelectorAll("#fileFilterChips .chip").forEach((chip) => {
            chip.addEventListener("click", () => {
                document.querySelectorAll("#fileFilterChips .chip").forEach((c) => c.classList.remove("active"));
                chip.classList.add("active");
                fileFilter = chip.dataset.filefilter;
                renderFilesPage();
            });
        });
        $("dashNewProjectBtn").addEventListener("click", () => window.Start.openNewProjectModal());
        $("dashGoStartBtn").addEventListener("click", () => window.Start.show());
        $("filesNewProjectBtn").addEventListener("click", () => window.Start.openNewProjectModal());
        $("dashSeeFiles").addEventListener("click", () => navigate("files"));
        $("qaAddFile").addEventListener("click", addFiles);
        $("qaTranslate").addEventListener("click", () => navigate("editor"));
        $("qaAi").addEventListener("click", () => navigate("batch"));
        $("qaExport").addEventListener("click", () => navigate("exportpage"));
        $("topSaveButton").addEventListener("click", saveProject);
    }

    function $(id) { return document.getElementById(id); }

    /* ---------------------------------------------- apply state */
    function applyWsState(state) {
        const st = LF.state;
        st.ws.hasProject = !!state.has_project;
        st.ws.name = state.project.name || "";
        st.ws.path = state.project.path || "";
        st.ws.files = state.project.files || [];
        st.ws.activeFileId = state.project.active_file_id || null;
        st.ws.statistics = state.project.statistics || st.ws.statistics;
        st.ws.projectsRoot = state.projects_root || "";
        // LF-BUG-013: carry the project's real «last updated» timestamp
        // (the projects page renders ws.updatedAt || "—").
        st.ws.updatedAt = state.project.updated_at || st.ws.updatedAt || "";

        if (state.loaded_file) {
            Editor.applyFilePayload(state.loaded_file);
        }
        refreshTopbar();
        renderDashboard();
        renderFilesPage();
        renderEditorPageVisibility();
        renderBatchPage();
        renderExportPage();
    }

    function refreshTopbar() {
        const chip = $("topProjectChip");
        if (LF.state.ws.hasProject) {
            chip.style.display = "inline-flex";
            $("topProjectName").textContent = LF.state.ws.name;
        } else {
            chip.style.display = "none";
            $("topProjectName").textContent = "";
        }
    }

    /* ---------------------------------------------- dashboard */
    function renderDashboard() {
        const has = LF.state.ws.hasProject;
        $("dashWorkspaceEmpty").style.display = has ? "none" : "block";
        $("dashWorkspaceBody").style.display = has ? "block" : "none";
        if (!has) return;

        const ws = LF.state.ws;
        $("dashProjectName").textContent = ws.name;
        $("dashProjectPath").textContent = ws.path;
        $("dashProjectPath").title = ws.path;

        const agg = ws.statistics;
        $("statTotalLines").textContent = toFa(agg.total || 0);
        $("statPendingLines").textContent = toFa(agg.pending || 0);
        $("statPercent").textContent = toFa(Math.round(agg.percent || 0)) + "٪";
        $("statFilesCount").textContent = toFa(ws.files.length);

        // حلقه پیشرفت
        const percent = Math.round(agg.percent || 0);
        const circumference = 339.3;
        $("dashRing").style.strokeDashoffset = String(circumference * (1 - percent / 100));
        $("dashRingPercent").textContent = toFa(percent) + "٪";
        $("dashBar").style.width = percent + "%";
        $("dashBarText").textContent =
            toFa(agg.translated || 0) + " از " + toFa(agg.total || 0) + " خط ترجمه شده" +
            (agg.failed ? " — " + toFa(agg.failed) + " خط ناموفق" : "");

        const activeFile = ws.files.find((f) => f.id === ws.activeFileId);
        $("dashActiveFileBadge").textContent = activeFile
            ? "فایل فعال: " + activeFile.name
            : "فایل فعالی باز نیست";
        $("dashRingDetail").textContent = activeFile && activeFile.stats
            ? "پیشرفت فایل فعال «" + activeFile.name + "»: " + toFa(activeFile.stats.percent) + "٪ — " +
              toFa(activeFile.stats.pending) + " خط باقی مانده."
            : "برای شروع، یک فایل به پروژه اضافه کن.";

        renderDashFiles();
        renderActivity();
    }

    function renderDashFiles() {
        const box = $("dashFilesList");
        const files = LF.state.ws.files || [];
        if (!files.length) {
            box.innerHTML =
                '<div class="empty"><div class="empty-icon"><svg><use href="#i-folder"/></svg></div>' +
                "هنوز فایلی در پروژه نیست.<br>فایل‌های TXT بازی را اضافه کن تا هر کدام مستقل ترجمه شوند." +
                '<div style="margin-top:12px"><button class="btn primary sm" id="dashAddFileBtn">افزودن فایل</button></div></div>';
            const btn = document.getElementById("dashAddFileBtn");
            if (btn) btn.addEventListener("click", addFiles);
            return;
        }
        const frag = document.createDocumentFragment();
        files.slice(0, 6).forEach((f) => {
            const row = document.createElement("div");
            row.className = "activity-row";
            const stats = f.stats || {};
            row.innerHTML =
                '<span class="a-dot ' + (stats.pending === 0 && stats.total ? "info" : "warning") + '"></span>' +
                '<span class="a-text"><b>' + escapeHtml(f.name) + "</b> — " +
                toFa(stats.translated || 0) + "/" + toFa(stats.total || 0) + " خط (" +
                toFa(stats.percent || 0) + "٪)</span>" +
                '<span class="a-time">' + escapeHtml(fileStatusBadge(stats)) + "</span>";
            row.style.cursor = "pointer";
            row.addEventListener("click", () => openFileAndGo(f.id));
            frag.appendChild(row);
        });
        box.innerHTML = "";
        box.appendChild(frag);
    }

    function renderActivity() {
        const box = $("dashActivity");
        window.Logs && window.Logs.recentForDashboard(5).then((rows) => {
            if (rows) {
                box.innerHTML = rows || '<div class="empty">فعالیتی ثبت نشده است.</div>';
            }
        });
    }

    /* ---------------------------------------------- files page */
    function renderFilesPage() {
        const has = LF.state.ws.hasProject;
        $("filesNoProject").style.display = has ? "none" : "block";
        $("filesBody").style.display = has ? "block" : "none";
        if (!has) return;

        const agg = LF.state.ws.statistics;
        $("filesProjectMeta").innerHTML =
            metaItem("نام پروژه", escapeHtml(LF.state.ws.name)) +
            metaItem("فایل‌ها", toFa(LF.state.ws.files.length)) +
            metaItem("خطوط کل", toFa(agg.total || 0)) +
            metaItem("ترجمه‌شده", toFa(agg.translated || 0)) +
            metaItem("پیشرفت", toFa(Math.round(agg.percent || 0)) + "٪");

        renderFileRows();
    }

    function metaItem(label, value) {
        return '<div class="meta-item"><div class="meta-label">' + label + '</div>' +
            '<div class="meta-value">' + value + "</div></div>";
    }

    function renderFileRows() {
        const list = $("filesList");
        let files = LF.state.ws.files || [];

        if (fileSearchQuery) {
            files = files.filter((f) => f.name.toLowerCase().includes(fileSearchQuery));
        }
        if (fileFilter === "pending") {
            files = files.filter((f) => f.stats && f.stats.pending > 0);
        } else if (fileFilter === "done") {
            files = files.filter((f) => f.stats && f.stats.total && f.stats.pending === 0 && f.stats.failed === 0);
        }

        if (!files.length) {
            list.innerHTML = LF.state.ws.files.length
                ? '<div class="empty">فایلی با این فیلتر یا جست‌وجو پیدا نشد.</div>'
                : '<div class="empty"><div class="empty-icon"><svg><use href="#i-file"/></svg></div>' +
                  "هنوز فایلی در این پروژه نیست.<br>با دکمه «افزودن فایل» می‌توانی چند فایل را همزمان اضافه کنی.</div>";
            return;
        }

        const frag = document.createDocumentFragment();
        files.forEach((f) => {
            const stats = f.stats || { total: 0, translated: 0, pending: 0, failed: 0, percent: 0 };
            const isActive = f.id === LF.state.ws.activeFileId;
            const row = document.createElement("div");
            row.className = "file-row" + (isActive ? " active" : "");
            row.innerHTML =
                '<div class="fr-icon"><svg><use href="#i-file"/></svg></div>' +
                '<div class="fr-main">' +
                    '<div class="fr-name">' + escapeHtml(f.name) +
                        (isActive ? '<span class="badge blue">فعال</span>' : "") +
                        '<span class="badge ' + badgeClass(stats) + '">' + escapeHtml(fileStatusBadge(stats)) + "</span>" +
                    "</div>" +
                    '<div class="fr-sub">' +
                        escapeHtml((f.type || "txt").toUpperCase()) + " • " + formatSize(f.size || 0) +
                        " • " + toFa(f.lines || 0) + " خط (" + toFa(stats.total || 0) + " قابل ترجمه)" +
                        " • کدگذاری " + escapeHtml(f.encoding || "؟") +
                    "</div>" +
                "</div>" +
                '<div class="fr-progress">' +
                    '<div class="progress green"><span style="width:' + (stats.percent || 0) + '%"></span></div>' +
                    '<div class="fp-text"><span>' + toFa(stats.translated || 0) + " ترجمه‌شده</span>" +
                    "<span>" + toFa(stats.pending || 0) + " در انتظار" +
                    (stats.failed ? " | " + toFa(stats.failed) + " ناموفق" : "") + "</span></div>" +
                "</div>" +
                '<div class="fr-actions">' +
                    '<button class="icon-btn" data-act="open" title="باز کردن برای ترجمه"><svg><use href="#i-translate"/></svg></button>' +
                    '<button class="icon-btn" data-act="reanalyze" title="تحلیل مجدد"><svg><use href="#i-refresh"/></svg></button>' +
                    '<button class="icon-btn" data-act="export" title="خروجی این فایل"><svg><use href="#i-export"/></svg></button>' +
                    '<button class="icon-btn danger" data-act="remove" title="حذف فایل"><svg><use href="#i-trash"/></svg></button>' +
                "</div>";

            row.querySelector('[data-act="open"]').addEventListener("click", () => openFileAndGo(f.id));
            row.querySelector('[data-act="reanalyze"]').addEventListener("click", () => reanalyzeFile(f));
            row.querySelector('[data-act="export"]').addEventListener("click", () => exportFile(f));
            row.querySelector('[data-act="remove"]').addEventListener("click", () => removeFile(f));
            frag.appendChild(row);
        });
        list.innerHTML = "";
        list.appendChild(frag);
    }

    function badgeClass(stats) {
        if (!stats || !stats.total) return "gray";
        if (stats.pending === 0 && stats.failed === 0) return "green";
        if (stats.translated > 0) return "blue";
        return "purple";
    }

    async function addFiles() {
        if (!LF.state.ws.hasProject) { showWarn("ابتدا یک پروژه باز کن."); return; }
        try {
            const picked = await callBridge("ws_browse_add_files");
            if (!picked.success) { showError(picked.error); return; }
            if (picked.cancelled) return;
            const res = await callBridge("ws_add_files", JSON.stringify(picked.paths));
            if (!res.success) { showError(res.error); return; }
            if (res.added && res.added.length) {
                toast("success", toFa(res.added.length) + " فایل افزوده و تحلیل شد.");
            }
            (res.errors || []).forEach((err) => showError("افزودن فایل ناموفق: " + err.error));
            applyWsState(res);
            if (res.loaded_file) Editor.applyFilePayload(res.loaded_file);
            renderFilesPage();
            window.Editor.renderSwitchers();
        } catch (e) { showError(String(e)); }
    }

    async function openFileAndGo(fileId) {
        try {
            const res = await callBridge("ws_open_file", fileId);
            if (!res.success) { showError(res.error); return; }
            Editor.applyFilePayload(res);
            applyWsState(await callBridge("ws_get_state"));
            navigate("editor");
        } catch (e) { showError(String(e)); }
    }

    async function reanalyzeFile(f) {
        const sure = await confirmDialog({
            title: "تحلیل مجدد فایل",
            subtitle: "ترجمه‌های خطوط تغییرنکرده حفظ می‌شوند.",
            text: 'فایل «' + f.name + "» دوباره تحلیل شود؟ ترجمه‌های موجود روی خطوطی که متنشان تغییری نکرده باقی می‌مانند.",
            yesLabel: "تحلیل مجدد",
            icon: "blue",
        });
        if (!sure) return;
        try {
            const res = await callBridge("ws_reanalyze_file", f.id);
            if (!res.success) { showError(res.error); return; }
            applyWsState(res);
            toast("success", "فایل «" + f.name + "» دوباره تحلیل شد.");
        } catch (e) { showError(String(e)); }
    }

    async function exportFile(f) {
        try {
            const res = await callBridge("ws_export_to_project_dir", f.id);
            if (!res.success) { showError(res.error); return; }
            toast("success", "خروجی «" + f.name + "» ساخته شد: " + shortPath(res.summary.path));
            applyWsState(await callBridge("ws_get_state"));
        } catch (e) { showError(String(e)); }
    }

    async function removeFile(f) {
        const stats = f.stats || {};
        const sure = await confirmDialog({
            title: "حذف فایل از پروژه",
            subtitle: "این عملیات بازگشت‌پذیر نیست.",
            text: 'فایل «' + f.name + "» به‌همراه همه ترجمه‌های ذخیره‌شده‌اش (" +
                toFa(stats.translated || 0) + " خط ترجمه) از پروژه حذف شود؟ فایل اصلی سیستم شما دست‌نخورده می‌ماند.",
            yesLabel: "بله، حذف کن",
        });
        if (!sure) return;
        try {
            const res = await callBridge("ws_remove_file", f.id);
            if (!res.success) { showError(res.error); return; }
            applyWsState(res);
            toast("success", "فایل «" + f.name + "» از پروژه حذف شد.");
        } catch (e) { showError(String(e)); }
    }

    /* ---------------------------------------------- editor page gating */
    function renderEditorPageVisibility() {
        const has = LF.state.ws.hasProject && !!LF.state.file.id;
        $("editorNoProject").style.display = has ? "none" : "block";
        $("editorBody").style.display = has ? "block" : "none";
    }

    /* ---------------------------------------------- batch / export pages */
    function renderBatchPage() {
        window.Batch && window.Batch.renderPage();
        if (LF.state.ws.hasProject) {
            window.Editor.renderSwitchers();
        }
    }

    function renderExportPage() {
        window.ExportPage && window.ExportPage.renderPage();
        if (LF.state.ws.hasProject) {
            window.Editor.renderSwitchers();
        }
    }

    /* ---------------------------------------------- save */
    async function saveProject() {
        if (!LF.state.ws.hasProject) { showWarn("پروژه‌ای باز نیست."); return; }
        try {
            const res = await callBridge("ws_save");
            if (!res.success) { showError(res.error); return; }
            // LF-BUG-011: ws_save returns fresh project statistics; apply
            // them so the dashboard/files aggregates are not stale after a
            // manual save.
            if (res.statistics) {
                LF.state.ws.statistics = res.statistics;
                renderDashboard();
                renderFilesPage();
            }
            toast("success",
                "پروژه ذخیره شد — " + toFa(res.statistics.translated) + " از " +
                toFa(res.statistics.total) + " خط ترجمه‌شده.");
        } catch (e) { showError(String(e)); }
    }

    async function refreshFromCore() {
        try {
            const state = await callBridge("ws_get_state");
            if (state.success) applyWsState(state);
            const segRes = await callBridge("get_segments");
            if (segRes.success) {
                const statRes = await callBridge("get_translation_statistics");
                Editor.setSegments(segRes.segments, statRes.success ? statRes.statistics : null);
            }
        } catch (e) { /* silent refresh */ }
    }

    return {
        init, applyWsState, refreshTopbar, renderDashboard, renderFilesPage,
        renderEditorPageVisibility, renderBatchPage, renderExportPage,
        saveProject, refreshFromCore, addFiles,
    };
})();
