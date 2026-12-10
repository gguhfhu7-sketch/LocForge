/* LocForge — editor.js: ویرایشگر ترجمه؛ فهرست خطوط، فیلتر، جست‌وجو، ذخیره ترجمه.
   ترجمه فقط روی فایل فعال انجام می‌شود. */

window.Editor = (function () {

    let visibleIds = [];
    // شناسه سگمنتی که الان در پنل ویرایش رندر شده است
    let renderedSegId = null;
    // پیش‌نویس تایپ‌شده هر خط (قبل از ذخیره) تا با رندر مجدد پاک نشود
    const drafts = {};

    function init() {
        // جست‌وجو با تاخیر کوتاه اعمال می‌شود تا برای هر کلید، کل فهرست رندر
        // نشود و تایپ روان بماند.
        let searchTimer = null;
        $("searchInput").addEventListener("input", () => {
            LF.state.searchQuery = $("searchInput").value.trim();
            clearTimeout(searchTimer);
            searchTimer = setTimeout(renderList, 180);
        });
        document.querySelectorAll("#filterChips .chip").forEach((chip) => {
            chip.addEventListener("click", () => {
                document.querySelectorAll("#filterChips .chip").forEach((c) => c.classList.remove("active"));
                chip.classList.add("active");
                LF.state.filterStatus = chip.dataset.filter;
                renderList();
            });
        });
        $("saveTranslationButton").addEventListener("click", () => saveCurrent(false));
        $("prevSegmentButton").addEventListener("click", () => step(-1));
        $("nextSegmentButton").addEventListener("click", () => step(1));
        $("duplicateButton").addEventListener("click", applyDuplicate);
        $("resetSegmentButton").addEventListener("click", resetCurrent);
        $("aiStartButton").addEventListener("click", () => window.Batch && window.Batch.startFromEditor());
        $("aiCancelButton").addEventListener("click", cancelAi);
        $("editorTranslation").addEventListener("keydown", (e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                saveCurrent(false);
            }
        });
        $("editorBackButton").addEventListener("click", () => navigate("files"));
        $("editorGoFilesBtn").addEventListener("click", () => navigate("files"));
        // هر تایپ در کادر ترجمه، بلافاصله به‌عنوان پیش‌نویس همان خط نگه داشته می‌شود
        $("editorTranslation").addEventListener("input", () => {
            const seg = currentSegment();
            if (seg) drafts[seg.id] = $("editorTranslation").value;
        });
    }

    function $(id) { return document.getElementById(id); }

    /* ---------------------------------------------- load a file */
    async function loadActiveFile(fileId) {
        try {
            const res = await callBridge("ws_open_file", fileId);
            if (!res.success) { showError(res.error); return false; }
            applyFilePayload(res);
            renderList();
            // LF-BUG-010: a file switch must refresh the WHOLE workspace
            // state (active file id, dashboard badge, per-file stats) —
            // otherwise dashboard/files/batch pages keep stale metadata.
            try {
                const st = await callBridge("ws_get_state");
                if (st.success && window.Workspace) {
                    window.Workspace.applyWsState(st);
                }
            } catch (e) { /* keep going with local state */ }
            if (LF.state.currentPage === "editor" || LF.state.currentPage === "files") {
                renderWorkspaceIfVisible();
            }
            return true;
        } catch (e) { showError(String(e)); return false; }
    }

    function applyFilePayload(res) {
        const st = LF.state;
        // با تعویض فایل، پیش‌نویس‌های فایل قبلی دیگر معنا ندارند
        if (st.file.id !== res.file.id) {
            for (const k of Object.keys(drafts)) delete drafts[k];
            renderedSegId = null;
        }
        st.file.id = res.file.id;
        st.file.name = res.file.name;
        st.file.metadata = res.metadata;
        st.statistics = res.statistics;
        st.file.segments = res.segments || [];
        st.file.segmentsById = {};
        st.file.segments.forEach((s) => (st.file.segmentsById[s.id] = s));
        const first = st.file.segments.find((s) => s.status === "pending") || st.file.segments[0];
        st.selectedId = first ? first.id : null;
        updateStatsView(res.statistics);
        renderFileHeader(res);
        renderSwitchers();
        renderEditor();
    }

    function renderFileHeader(res) {
        $("editorFileName").textContent = res.file.name;
        const m = res.metadata || {};
        $("editorFileMeta").textContent =
            toFa(m.line_count || 0) + " خط | کدگذاری " + (m.encoding || "؟") +
            " | " + formatSize(m.size || 0);
    }

    function renderSwitchers() {
        // چرخ‌و‌فیل فایل در ویرایشگر / ترجمه گروهی / خروجی
        const files = LF.state.ws.files || [];
        const active = LF.state.file.id;
        // LF-BUG-002 (UI side): switching files during an AI run is how a
        // result for file A landed in file B — the switchers stay disabled
        // until the run finishes (the core refuses too, as a backstop).
        const locked = !!LF.state.aiRunning;
        const mount = (id, onClick) => {
            const el = $(id);
            if (!el) return;
            el.innerHTML = "";
            files.forEach((f) => {
                const chip = document.createElement("button");
                chip.className = "chip" + (f.id === active ? " active" : "");
                chip.textContent = f.name;
                chip.title = f.name + " — " + (f.stats ? fileStatusBadge(f.stats) : "");
                chip.disabled = locked && f.id !== active;
                chip.addEventListener("click", () => { if (!locked) onClick(f.id); });
                el.appendChild(chip);
            });
        };
        mount("editorFileSwitcher", (fid) => { if (fid !== active) loadActiveFile(fid); });
        mount("batchFileSwitcher", (fid) => { if (fid !== active) loadActiveFile(fid); });
        mount("exportFileSwitcher", (fid) => { if (fid !== active) loadActiveFile(fid); });
    }

    function renderWorkspaceIfVisible() {
        if (window.Workspace) {
            window.Workspace.renderEditorPageVisibility();
            window.Workspace.renderBatchPage();
            window.Workspace.renderExportPage();
        }
    }

    /* ---------------------------------------------- list rendering */
    function filteredSegments() {
        const st = LF.state;
        const q = st.searchQuery.toLowerCase();
        return st.file.segments.filter((s) => {
            if (st.filterStatus === "pending" && s.status !== "pending") return false;
            if (st.filterStatus === "translated" && s.status !== "translated") return false;
            if (st.filterStatus === "failed" && s.status !== "failed") return false;
            if (q) {
                const hay = (s.original + " " + (s.translated || "")).toLowerCase();
                if (!hay.includes(q) && String(s.line_number) !== q) return false;
            }
            return true;
        });
    }

    function renderList() {
        const list = $("segmentList");
        if (!LF.state.file.segments.length) {
            list.innerHTML =
                '<div class="empty"><div class="empty-icon"><svg><use href="#i-file"/></svg></div>' +
                "این فایل هنوز خط قابل ترجمه‌ای ندارد یا تحلیل نشده است.</div>";
            $("segmentCount").textContent = "۰ خط";
            visibleIds = [];
            renderEditor();
            return;
        }
        const rows = filteredSegments();
        visibleIds = rows.map((s) => s.id);
        $("segmentCount").textContent = toFa(rows.length) + " از " + toFa(LF.state.file.segments.length) + " خط";

        if (!rows.length) {
            list.innerHTML = '<div class="empty">هیچ خطی با این فیلتر یا جست‌وجو پیدا نشد.</div>';
            renderEditor();
            return;
        }

        const frag = document.createDocumentFragment();
        rows.slice(0, 400).forEach((s) => {
            const item = document.createElement("div");
            item.className = "segment-item" + (s.id === LF.state.selectedId ? " selected" : "");
            item.dataset.id = s.id;
            item.innerHTML =
                '<span class="st-num num">' + toFa(s.line_number) + "</span>" +
                '<span class="st-text">' + escapeHtml(s.translated || s.original) + "</span>" +
                '<span class="st-status ' + s.status + '" title="' + statusBadgeFa(s.status) + '"></span>';
            item.addEventListener("click", () => selectSegment(s.id, true));
            frag.appendChild(item);
        });
        list.innerHTML = "";
        list.appendChild(frag);
        renderEditor();
    }

    /* ---------------------------------------------- editor panel */
    function selectSegment(id, scroll) {
        LF.state.selectedId = id;
        document.querySelectorAll(".segment-item").forEach((el) => {
            el.classList.toggle("selected", Number(el.dataset.id) === id);
        });
        if (scroll) {
            const el = document.querySelector('.segment-item[data-id="' + id + '"]');
            if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
        }
        renderEditor();
    }

    function currentSegment() {
        return LF.state.file.segmentsById[LF.state.selectedId] || null;
    }

    function renderEditor() {
        const seg = currentSegment();
        const ta = $("editorTranslation");
        const title = $("selectedLineTitle");
        const original = $("editorOriginal");
        const phBox = $("placeholderChips");
        const errBox = $("editorError");
        const warnBox = $("editorWarn");

        errBox.style.display = "none";
        warnBox.style.display = "none";

        if (!seg) {
            renderedSegId = null;
            title.textContent = "خطی انتخاب نشده";
            original.textContent = "برای شروع، از فهرست بالا یک خط را انتخاب کن.";
            ta.value = "";
            ta.disabled = true;
            ["saveTranslationButton", "prevSegmentButton", "nextSegmentButton",
                "duplicateButton", "resetSegmentButton"].forEach((id) => ($(id).disabled = true));
            phBox.innerHTML = "";
            $("translationStatus").className = "status-pill";
            $("translationStatus").textContent = "آماده";
            return;
        }

        title.textContent = "خط شماره " + toFa(seg.line_number) + (seg.is_duplicate ? " (تکراری)" : "");
        original.textContent = seg.original || "—";
        ta.disabled = false;

        // مقدار کادر ترجمه فقط وقتی عوض می‌شود که خط عوض شده یا کاربر مشغول
        // تایپ نیست؛ این‌طوری تایپ کاربر وسط کار با رندر مجدد پاک نمی‌شود.
        const isTyping = renderedSegId === seg.id && document.activeElement === ta;
        if (!isTyping) {
            ta.value = drafts[seg.id] !== undefined
                ? drafts[seg.id]
                : (seg.status === "translated" ? (seg.translated || "") : "");
        }
        renderedSegId = seg.id;

        // placeholder ها
        phBox.innerHTML = "";
        (seg.placeholders || []).forEach((ph, i) => {
            const chip = document.createElement("span");
            chip.className = "ph-token";
            chip.textContent = "__LF_PH_" + i + "__ ← " + ph;
            chip.title = "کلیک = درج توکن در ترجمه";
            chip.addEventListener("click", () => {
                ta.value += (ta.value ? " " : "") + "__LF_PH_" + i + "__";
                ta.focus();
            });
            phBox.appendChild(chip);
        });
        if (!(seg.placeholders || []).length) {
            phBox.innerHTML = '<span class="subtitle">بدون Placeholder</span>';
        }

        $("saveTranslationButton").disabled = false;
        $("prevSegmentButton").disabled = !neighborInVisible(-1);
        $("nextSegmentButton").disabled = !neighborInVisible(1);
        $("duplicateButton").disabled = !seg.is_duplicate;
        $("resetSegmentButton").disabled = seg.status !== "translated";

        const pill = $("translationStatus");
        if (seg.status === "translated") {
            pill.className = "status-pill done";
            pill.textContent = "ترجمه‌شده";
        } else if (seg.status === "failed") {
            pill.className = "status-pill error";
            pill.textContent = "ناموفق";
            if (seg.error) {
                errBox.textContent = "خطای ترجمه قبلی: " + seg.error;
                errBox.style.display = "block";
            }
        } else {
            pill.className = "status-pill active";
            pill.textContent = "در انتظار ترجمه";
        }
    }

    function neighborInVisible(direction) {
        const idx = visibleIds.indexOf(LF.state.selectedId);
        const next = idx + direction;
        return next >= 0 && next < visibleIds.length ? visibleIds[next] : null;
    }

    function step(direction) {
        const next = neighborInVisible(direction);
        if (next !== null) selectSegment(next, true);
    }

    /* ---------------------------------------------- save / reset */
    async function saveCurrent(force) {
        const seg = currentSegment();
        if (!seg) return;
        const text = $("editorTranslation").value.trim();
        try {
            const method = force ? "force_update_translation" : "update_translation";
            const res = await callBridge(method, seg.id, text);
            if (!res.success) {
                const errBox = $("editorError");
                errBox.textContent = res.error + " — برای ذخیره با وجود مشکل از دکمه «ذخیره با وجود خطا» استفاده کن یا Placeholderها را درست کن.";
                errBox.style.display = "block";
                return;
            }
            seg.status = res.segment.status;
            seg.translated = res.segment.translated;
            seg.error = res.segment.error || "";
            delete drafts[seg.id];
            LF.state.statistics = res.statistics;
            updateStatsView(res.statistics);
            renderList();
            const warnBox = $("editorWarn");
            if (res.warnings && res.warnings.length) {
                warnBox.textContent = "هشدارها: " + res.warnings.join("؛ ");
                warnBox.style.display = "block";
            }
            step(1);
            toast("success", "ترجمه خط " + toFa(seg.line_number) + " ذخیره شد.");
        } catch (e) { showError(String(e)); }
    }

    async function applyDuplicate() {
        const seg = currentSegment();
        if (!seg) return;
        try {
            const res = await callBridge("apply_duplicate", seg.id);
            if (!res.success) { showError(res.error); return; }
            if (res.applied) {
                const lookup = await callBridge("get_segment", seg.id);
                if (lookup.success) {
                    Object.assign(LF.state.file.segmentsById[seg.id], lookup.segment);
                }
                LF.state.statistics = res.statistics;
                renderList();
                renderEditor();
                toast("success", "ترجمه خط اصلی روی این خط تکراری اعمال شد.");
            } else {
                showWarn("برای این تکرار، ترجمه‌ای در خط اصلی ذخیره نشده است.");
            }
        } catch (e) { showError(String(e)); }
    }

    async function resetCurrent() {
        const seg = currentSegment();
        if (!seg) return;
        try {
            const res = await callBridge("reset_translation", seg.id);
            if (!res.success) { showError(res.error); return; }
            seg.translated = "";
            seg.status = "pending";
            seg.error = "";
            delete drafts[seg.id];
            LF.state.statistics = res.statistics;
            updateStatsView(res.statistics);
            renderList();
            renderEditor();
        } catch (e) { showError(String(e)); }
    }

    /* ذخیره با وجود خطا (از خود خطای اعتبارسنجی در دسترس است) */
    async function forceSaveCurrent() {
        const seg = currentSegment();
        if (!seg) return;
        const text = $("editorTranslation").value.trim();
        try {
            const res = await callBridge("force_update_translation", seg.id, text, true);
            if (!res.success) { showError(res.error); return; }
            seg.status = res.segment.status;
            seg.translated = res.segment.translated;
            seg.error = res.segment.error || "";
            delete drafts[seg.id];
            LF.state.statistics = res.statistics;
            updateStatsView(res.statistics);
            renderList();
            step(1);
        } catch (e) { showError(String(e)); }
    }

    /* ---------------------------------------------- stats bar */
    function updateStatsView(stats) {
        if (!stats) return;
        LF.state.statistics = stats;
        const percent = stats.total ? Math.round((stats.translated / stats.total) * 100) : 0;
        const pill = $("aiStatusPill");
        if (LF.state.aiRunning) {
            pill.className = "status-pill warn";
            pill.textContent = "در حال ترجمه...";
        }
        if (window.Workspace) window.Workspace.refreshTopbar();
    }

    /* ---------------------------------------------- AI run state */
    function onAiProgress(done, total) {
        const percent = total ? Math.round(done / total * 100) : 0;
        $("aiProgressBar").style.width = percent + "%";
        $("aiProgressText").textContent =
            toFa(done) + " از " + toFa(total) + " خط ترجمه شد (" + toFa(percent) + "٪) — فقط فایل فعال.";
        const pill = $("aiStatusPill");
        pill.className = "status-pill warn";
        pill.textContent = "در حال ترجمه " + toFa(percent) + "٪";
    }

    function onAiBatchStarted(idx, total, ids) {
        const log = $("batchLog");
        log.style.display = "block";
        log.insertAdjacentHTML("beforeend",
            '<div class="info">بچ ' + toFa(idx) + " از " + toFa(total) + " (" + toFa(ids.length) + " خط) ارسال شد...</div>");
        log.scrollTop = log.scrollHeight;
    }

    function onAiBatchDone(idx, total) {
        const log = $("batchLog");
        log.style.display = "block";
        log.insertAdjacentHTML("beforeend",
            '<div class="ok">بچ ' + toFa(idx) + " از " + toFa(total) + " تمام شد.</div>");
        log.scrollTop = log.scrollHeight;
    }

    function onAiSegmentResult(id, translated, error) {
        const seg = LF.state.file.segmentsById[id];
        if (!seg) return;
        if (error) {
            seg.status = "failed";
            seg.error = error;
        } else {
            seg.status = "translated";
            seg.translated = translated;
            seg.error = "";
            delete drafts[id]; // نتیجه هوش مصنوعی جایگزین پیش‌نویس قدیمی می‌شود
        }
        const item = document.querySelector('.segment-item[data-id="' + id + '"]');
        if (item) {
            item.querySelector(".st-status").className = "st-status " + seg.status;
            item.querySelector(".st-text").textContent = seg.translated || seg.original;
        }
        if (id === LF.state.selectedId) renderEditor();
    }

    function onAiFinished(summaryJson) {
        let summary = {};
        try { summary = JSON.parse(summaryJson); } catch (e) { /* noop */ }
        // همه‌چیز از مسیر واحد Batch.finishFromCore (سیگنال یا watchdog)
        window.Batch && window.Batch.onRunFinished({ finished_summary: summary });
    }

    function onAiFailed(message) {
        window.Batch && window.Batch.onRunFinished({ last_error: message });
    }

    function setAiButtons(running) {
        $("aiStartButton").disabled = running;
        $("aiCancelButton").disabled = !running;
    }

    async function cancelAi() {
        try {
            const res = await callBridge("cancel_ai_translation");
            if (!res.success) { showError(res.error); return; }
            toast("info", "درخواست لغو ثبت شد؛ پس از پایان بچ جاری متوقف می‌شود.");
        } catch (e) { showError(String(e)); }
    }

    function refreshStats() {
        updateStatsView(LF.state.statistics);
        renderList();
    }

    function setSegments(segments, statistics) {
        LF.state.file.segments = segments || [];
        LF.state.file.segmentsById = {};
        LF.state.file.segments.forEach((s) => (LF.state.file.segmentsById[s.id] = s));
        if (statistics) LF.state.statistics = statistics;
        if (!LF.state.file.segments.some((s) => s.id === LF.state.selectedId)) {
            const first = LF.state.file.segments.find((s) => s.status === "pending") || LF.state.file.segments[0];
            LF.state.selectedId = first ? first.id : null;
        }
        renderList();
    }

    return {
        init, loadActiveFile, applyFilePayload, renderList, refreshStats,
        setSegments, updateStatsView, renderSwitchers, forceSaveCurrent,
        selectSegment, saveCurrent,
        onAiProgress, onAiBatchStarted, onAiBatchDone, onAiSegmentResult,
        onAiFinished, onAiFailed, setAiButtons,
        get currentSegment() { return currentSegment; },
    };
})();
