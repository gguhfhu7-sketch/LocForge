/* LocForge — tests/ui_fake_bridge.js
  dev-only fake QWebChannel bridge that mimics the Python core realistically
   (mutable state, signals, async replies). Lets the full UI be tested in a
   plain browser without Qt. Inject after the page loads:
       eval(atob(<base64 of this file>));
*/
(function () {
    "use strict";

    /* ------------------------------------------------ fake core state */
    const core = { projects: [], ws: null, logs: [], seq: 1, projectsRoot: "C:\\Games\\LocForgeProjects", run: null, previewReady: null, failedOnce: new Set() };

    function log(level, message) {
        core.logs.push({ seq: core.seq++, date: "2026-11-07", time: new Date().toTimeString().slice(0, 8), level: String(level).toUpperCase(), source: "core.test", message: message });
        if (core.logs.length > 300) core.logs.splice(0, core.logs.length - 300);
    }

    function mkSegment(i, n) {
        const translated = i <= Math.floor(n / 2);
        return {
            id: i, line_number: i,
            original: "Hello line " + i + (i % 2 === 1 ? " {player_name}" : ""),
            translated: translated ? "سلام خط " + i + (i % 2 === 1 ? " {player_name}" : "") : "",
            status: translated ? "translated" : "pending",
            placeholders: i % 2 === 1 ? ["{player_name}"] : [],
            is_duplicate: i === 3,
            error: "",
        };
    }

    function fileStats(segments) {
        const st = { total: segments.length, translated: 0, pending: 0, failed: 0, percent: 0 };
        segments.forEach((s) => { st[s.status === "translated" ? "translated" : s.status === "failed" ? "failed" : "pending"]++; });
        st.percent = st.total ? Math.round(st.translated / st.total * 100) : 0;
        return st;
    }

    function mkFile(id, name, lines) {
        const segments = [];
        for (let i = 1; i <= lines; i++) segments.push(mkSegment(i, lines));
        return { id: id, name: name, type: "txt", size: lines * 40, lines: lines, encoding: "utf-8", segments: segments, stats: fileStats(segments) };
    }

    function aggStats(files) {
        const agg = { total: 0, translated: 0, pending: 0, failed: 0, percent: 0, files: files.length };
        files.forEach((f) => { agg.total += f.stats.total; agg.translated += f.stats.translated; agg.pending += f.stats.pending; agg.failed += f.stats.failed; });
        agg.percent = agg.total ? Math.round(agg.translated / agg.total * 100) : 0;
        return agg;
    }

    function activeFile() { return core.ws ? core.ws.files.find((f) => f.id === core.ws.active_file_id) : null; }

    function wsState(extra) {
        const p = core.ws;
        const out = {
            has_project: !!p,
            project: p ? { name: p.name, path: p.path, files: p.files.map((f) => ({ id: f.id, name: f.name, type: f.type, size: f.size, lines: f.lines, encoding: f.encoding, stats: f.stats })), active_file_id: p.active_file_id, statistics: aggStats(p.files) } : { name: "", path: "", files: [], active_file_id: null, statistics: {} },
            projects_root: core.projectsRoot,
        };
        if (p && p.active_file_id) out.loaded_file = filePayload(p.active_file_id);
        return Object.assign(out, extra || {});
    }

    function filePayload(fid) {
        const f = core.ws.files.find((x) => x.id === fid);
        return { file: { id: f.id, name: f.name }, metadata: { line_count: f.lines, encoding: f.encoding, size: f.size }, statistics: f.stats, segments: f.segments };
    }

    function ensureWs() { if (!core.ws) throw new Error("پروژه‌ای باز نیست."); }
    function activeFileOrThrow() { ensureWs(); const f = activeFile(); if (!f) throw new Error("فایل فعالی باز نیست."); return f; }

    /* ------------------------------------------------ signals */
    function Signal() { this.fns = []; }
    Signal.prototype.connect = function (fn) { this.fns.push(fn); };
    Signal.prototype.emit = function () { const a = arguments, self = this; this.fns.forEach(function (fn) { fn.apply(null, a); }); };

    /* ------------------------------------------------ AI run simulator */
    function startSimulatedRun(count) {
        const f = activeFile();
        const targets = f.segments.filter((s) => s.status === "pending" || s.status === "failed");
        // mirror the fixed core: failed lines targeted by this run are reset
        // to pending on the REAL entries so the UI error count drops at once
        targets.forEach(function (s) { if (s.status === "failed") { s.status = "pending"; s.error = ""; } });
        f.stats = fileStats(f.segments);
        core.run = { running: true, total: targets.length || count, progress: { done: 0, total: targets.length || count } };
        log("info", "ترجمه هوش مصنوعی آغاز شد (" + core.run.total + " خط).");
        setTimeout(function () {
            if (!core.run) return;
            bridge.aiBatchStarted.emit(1, 1, targets.map(function (s) { return s.id; }));
            core.run.progress = { done: Math.ceil(core.run.total / 2), total: core.run.total };
            bridge.aiProgress.emit(core.run.progress.done, core.run.total);
        }, 250);
        setTimeout(function () {
            if (!core.run) return;
            targets.forEach(function (s) {
                // fail each line only the FIRST time it is attempted; a retry
                // run succeeds it — mirrors transient validation failures
                const key = f.id + ":" + s.id;
                const shouldFail = s.id % 5 === 0 && !core.failedOnce.has(key);
                if (shouldFail) { core.failedOnce.add(key); s.status = "failed"; s.error = "پاسخ نامعتبر مدل"; bridge.aiSegmentResult.emit(s.id, "", s.error); log("error", "خط " + s.line_number + " ناموفق: پاسخ نامعتبر مدل"); }
                else { s.status = "translated"; s.translated = "ترجمه خودکار خط " + s.line_number + (s.placeholders.length ? " " + s.placeholders.join(" ") : ""); s.error = ""; bridge.aiSegmentResult.emit(s.id, s.translated, ""); }
            });
            f.stats = fileStats(f.segments);
            core.run.progress = { done: core.run.total, total: core.run.total };
            bridge.aiProgress.emit(core.run.total, core.run.total);
        }, 700);
        setTimeout(function () {
            if (!core.run) return;
            const st = f.stats;
            core.run.summary = { succeeded: st.translated, failed: st.failed, total: st.total, cancelled: false };
            log("info", "ترجمه گروهی تمام شد.");
            bridge.aiFinished.emit(JSON.stringify(core.run.summary));
            core.run = null;
        }, 1100);
    }

    /* ------------------------------------------------ handlers */
    const handlers = {
        get_start_state: function () {
            const last = core.projects[0];
            return { resume: last ? { name: last.name, path: last.path, files_count: last.files.length, statistics: aggStats(last.files) } : null };
        },
        ws_recent: function () {
            return { projects: core.projects.map(function (p) { return { name: p.name, path: p.path + "\\project.json", kind: "workspace", files_count: p.files.length, exists: p.exists !== false, last_opened: p.updated_at || "2026-11-07T10:00:00", updated_at: p.updated_at || "2026-11-07T10:00:00", statistics: aggStats(p.files) }; }) };
        },
        ws_create_project: function (name) {
            name = String(name || "").trim();
            if (!name) throw new Error("نام پروژه الزامی است.");
            if (core.projects.some(function (p) { return p.name === name; })) throw new Error("پروژه‌ای با این نام وجود دارد.");
            const p = { id: core.seq++, name: name, path: core.projectsRoot + "\\" + name, files: [], active_file_id: null, updated_at: "2026-11-07T11:00:00", exists: true };
            core.projects.unshift(p);
            core.ws = p;
            log("info", "پروژه ساخته شد: " + name);
            return wsState();
        },
        ws_get_state: function () { return wsState(); },
        ws_browse_project: function () { return { path: core.projects.length ? core.projects[0].path + "\\project.json" : "" }; },
        ws_open_project: function (path) {
            const dir = String(path || "").replace(/[\\/]project\.json$/, "");
            const p = core.projects.find(function (x) { return x.path === dir; });
            if (!p) throw new Error("پروژه پیدا نشد: " + path);
            p.exists = true;
            core.ws = p;
            log("info", "پروژه باز شد: " + p.name);
            return wsState();
        },
        ws_save: function () { ensureWs(); log("info", "پروژه ذخیره شد: " + core.ws.name); return { name: core.ws.name, statistics: aggStats(core.ws.files) }; },
        ws_browse_add_files: function () { return { paths: ["C:\\Game\\dialog_en.txt", "C:\\Game\\items_en.txt"] }; },
        ws_add_files: function (paths_json) {
            ensureWs();
            const paths = JSON.parse(paths_json);
            const added = [], errors = [];
            paths.forEach(function (p) {
                const name = p.split("\\").pop();
                if (core.ws.files.some(function (f) { return f.name === name; })) { errors.push({ path: p, error: "فایل تکراری است." }); return; }
                const f = mkFile("f" + core.seq++, name, 40);
                core.ws.files.push(f);
                added.push({ name: name, id: f.id });
                log("info", "فایل افزوده شد: " + name);
            });
            if (added.length && !core.ws.active_file_id) core.ws.active_file_id = core.ws.files[0].id;
            return wsState({ added: added, errors: errors });
        },
        ws_open_file: function (file_id) { const f = activeFileOrThrow(); const t = core.ws.files.find(function (x) { return x.id === file_id; }); if (!t) throw new Error("فایل پیدا نشد."); core.ws.active_file_id = file_id; log("info", "فایل باز شد: " + t.name); return filePayload(file_id); },
        ws_reanalyze_file: function (file_id) { ensureWs(); const f = core.ws.files.find(function (x) { return x.id === file_id; }); f.stats = fileStats(f.segments); return wsState(); },
        ws_remove_file: function (file_id) {
            ensureWs();
            const idx = core.ws.files.findIndex(function (x) { return x.id === file_id; });
            const removed = core.ws.files.splice(idx, 1)[0];
            if (core.ws.active_file_id === file_id) core.ws.active_file_id = core.ws.files.length ? core.ws.files[0].id : null;
            log("warning", "فایل حذف شد: " + removed.name);
            return wsState();
        },
        ws_export_to_project_dir: function (file_id) {
            const f = activeFileOrThrow();
            const st = f.stats;
            if (!st.translated) throw new Error("هیچ خطی ترجمه نشده است.");
            return { summary: { path: core.ws.path + "\\exports\\" + f.name.replace(/\.txt$/, "_translated.txt"), changed_lines: st.translated, encoding: f.encoding, warnings: [] } };
        },
        update_translation: function (segment_id, text) {
            const f = activeFileOrThrow();
            const s = f.segments.find(function (x) { return x.id === segment_id; });
            const phMissing = s.placeholders.filter(function (p) { return text.indexOf(p) === -1; });
            if (phMissing.length && s.placeholders.length) {
                return { success: false, error: "Placeholder‌های خط اصلی در ترجمه نیست: " + phMissing.join(", ") };
            }
            s.translated = text; s.status = "translated"; s.error = "";
            f.stats = fileStats(f.segments);
            return { segment: { id: s.id, status: s.status, translated: s.translated, error: "" }, statistics: f.stats, warnings: [] };
        },
        force_update_translation: function (segment_id, text) {
            const f = activeFileOrThrow();
            const s = f.segments.find(function (x) { return x.id === segment_id; });
            s.translated = text; s.status = "translated"; s.error = "";
            f.stats = fileStats(f.segments);
            return { segment: { id: s.id, status: s.status, translated: s.translated, error: "" }, statistics: f.stats, warnings: ["Placeholderها بررسی نشدند."] };
        },
        reset_translation: function (segment_id) {
            const f = activeFileOrThrow();
            const s = f.segments.find(function (x) { return x.id === segment_id; });
            s.translated = ""; s.status = "pending"; s.error = "";
            f.stats = fileStats(f.segments);
            return { statistics: f.stats };
        },
        apply_duplicate: function (segment_id) { const f = activeFileOrThrow(); const s = f.segments.find(function (x) { return x.id === segment_id; }); const main = f.segments.find(function (x) { return x.original === s.original && x.status === "translated"; }); if (!main) return { applied: false, statistics: f.stats }; s.translated = main.translated; s.status = "translated"; f.stats = fileStats(f.segments); return { applied: true, statistics: f.stats, segment: s }; },
        get_segment: function (segment_id) { const f = activeFileOrThrow(); return { segment: f.segments.find(function (x) { return x.id === segment_id; }) }; },
        get_segments: function () { const f = activeFileOrThrow(); return { segments: f.segments }; },
        get_translation_statistics: function () { const f = activeFileOrThrow(); return { statistics: f.stats }; },
        start_ai_translation: function () {
            const f = activeFileOrThrow();
            const pending = f.segments.filter(function (s) { return s.status === "pending" || s.status === "failed"; });
            if (!pending.length) return { nothing_to_do: true, message: "خط ترجمه‌نشده‌ای وجود ندارد." };
            startSimulatedRun(pending.length);
            return { started: true, count: pending.length };
        },
        get_ai_run_state: function () {
            if (core.run && core.run.running) {
                return { running: true, progress: core.run.progress || { done: 0, total: core.run.total } };
            }
            if (core.run) {
                // deliver the finished outcome once, then clear (mirror core)
                const payload = { running: false, progress: core.run.progress || null, finished_summary: core.run.summary };
                core.run = null;
                return payload;
            }
            return { running: false };
        },
        cancel_ai_translation: function () {
            log("warning", "درخواست لغو ثبت شد.");
            if (core.run) {
                const f = activeFile();
                // cancel is NOT an error: cancelled summary through the normal finish path
                const st = f ? f.stats : { translated: 0, failed: 0, total: 0 };
                core.run = { running: false, progress: null, summary: { succeeded: st.translated, failed: 0, total: st.total, cancelled: true } };
                bridge.aiFinished.emit(JSON.stringify(core.run.summary));
                core.run = null;
            }
            return { cancelling: true };
        },
        get_logs: function () { return { logs: core.logs.slice(-200).reverse() }; },
        get_log_path: function () { return { path: "C:\\Users\\tester\\AppData\\Local\\LocForge\\logs\\locforge.log" }; },
        clear_logs: function () { core.logs = []; return { message: "گزارش‌ها پاک شد." }; },
        get_settings: function () { return { settings: { preview_line_limit: 100, auto_save_project: true, continue_last_project: true, projects_root: core.projectsRoot } }; },
        update_settings: function (json) { const s = JSON.parse(json); if (s.preview_line_limit === 9999) throw new Error("مقدار نامعتبر است."); return { saved: true }; },
        ws_browse_projects_root: function () { return { path: "D:\\MyProjects" }; },
        ws_set_projects_root: function (path) { core.projectsRoot = path; return { projects_root: path }; },
        get_ai_settings: function () {
            const key = core.apiKey || "";
            const preview = key ? (key.length <= 8 ? "…" + key.slice(-2) : key.slice(0, 4) + "…" + key.slice(-4)) : "";
            return { keyring_available: true, current: { provider: "openai", model: "gpt-4o-mini", base_url: "", batch_size: 40, max_retries: 2, temperature: 0.3, timeout: 60, system_prompt: "" }, has_key: { openai: !!core.apiKey }, key_preview: { openai: preview } };
        },
        save_api_key: function (provider, key) {
            // mirror core behavior: strip invisible chars/whitespace/quotes/"Bearer "
            var k = String(key || "");
            k = k.replace(/[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g, "");
            k = k.trim().replace(/^['"«»“”‘’]+|['"«»“”‘’]+$/g, "");
            var m = k.match(/^bearer\s+(.+)$/i); if (m) k = m[1];
            k = k.split(/\s+/).join("").replace(/^['"«»“”‘’]+|['"«»“”‘’]+$/g, "");
            core.apiKey = k;
            log("info", "کلید API ذخیره شد.");
            return { message: "کلید ذخیره شد.", memory_only: false };
        },
        delete_api_key: function () { core.apiKey = null; return { message: "کلید حذف شد." }; },
        update_ai_settings: function (json) { const s = JSON.parse(json); if (!s.model) throw new Error("نام مدل نمی‌تواند خالی باشد."); return { saved: true }; },
        test_ai_connection: function () { return { ok: true, reply: "pong" }; },
        list_ai_models: function () { return { ok: true, models: ["gpt-4o-mini", "gpt-4o", "gpt-3.5-turbo"] }; },
        choose_output_path: function (suggested) { return { path: "D:\\out\\" + suggested }; },
        save_output: function () { const f = activeFileOrThrow(); return { summary: { path: "D:\\out\\x.txt", changed_lines: f.stats.translated, encoding: f.encoding, warnings: [] } }; },
        export_preview: function () { const f = activeFileOrThrow(); core.previewReady = f.stats; return { preview: "خط ۱: سلام خط 1\nخط ۲: ...", total_output_lines: f.lines, truncated: false, summary: { changed_lines: f.stats.translated, encoding: f.encoding, warnings: f.stats.failed ? ["خط ناموفق دارد"] : [] } }; },
        ws_rename: function (new_name) { ensureWs(); core.ws.name = new_name; return { name: new_name }; },
        ws_save_as: function (new_name) { ensureWs(); const p = JSON.parse(JSON.stringify(core.ws)); p.name = new_name; p.path = core.projectsRoot + "\\" + new_name; p.id = core.seq++; core.projects.unshift(p); return { name: new_name, path: p.path }; },
        ws_delete_project: function (path) { const dir = String(path).replace(/[\\/]project\.json$/, ""); const i = core.projects.findIndex(function (p) { return p.path === dir; }); core.projects.splice(i, 1); if (core.ws && core.ws.path === dir) core.ws = null; return { deleted: true }; },
        ws_close: function () { core.ws = null; return { message: "پروژه بسته شد." }; },
    };

    /* ------------------------------------------------ bridge object */
    const bridge = {
        operationLog: new Signal(), aiProgress: new Signal(), aiBatchStarted: new Signal(),
        aiBatchDone: new Signal(), aiSegmentResult: new Signal(), aiFinished: new Signal(),
        aiFailed: new Signal(), aiCancelled: new Signal(),
    };
    Object.keys(handlers).forEach(function (name) {
        bridge[name] = function () {
            const args = Array.prototype.slice.call(arguments);
            const cb = args.pop();
            let resp;
            try { resp = Object.assign({ success: true }, handlers[name].apply(null, args)); }
            catch (e) { resp = { success: false, error: String(e && e.message || e) }; }
            setTimeout(function () { cb(JSON.stringify(resp)); }, 4);
        };
    });

    window.__fakeCore = core;
    window.__injectFakeBridge = function () {
        LF.bridge = bridge;
        LF.connected = true;
        window.Start.setConnected(true);
        wireSignals();
        initModules();
        window.Start.show();
        log("info", "پل آزمایشی متصل شد.");
        return "fake-bridge-active";
    };
})();
