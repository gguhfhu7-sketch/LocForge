/* LocForge — settings.js: تنظیمات برنامه. */

window.SettingsPage = (function () {

    function init() {
        $("saveSettingsButton").addEventListener("click", save);
        $("browseProjectsRootButton").addEventListener("click", browseRoot);
    }

    function $(id) { return document.getElementById(id); }

    async function loadSettingsPage() {
        try {
            const res = await callBridge("get_settings");
            if (!res.success) { showError(res.error); return; }
            const s = res.settings || {};
            $("previewLimitInput").value = s.preview_line_limit || 100;
            $("autoSaveProject").checked = s.auto_save_project !== false;
            $("continueLastProject").checked = s.continue_last_project !== false;
            $("projectsRootPath").textContent = s.projects_root || "(پیش‌فرض: پوشه داده برنامه)";
            $("projectsRootPath").title = s.projects_root || "";
        } catch (e) { showError(String(e)); }

        try {
            const state = await callBridge("ws_get_state");
            if (state.success) {
                $("projectsRootPath").textContent = state.projects_root || "(پیش‌فرض)";
            }
        } catch (e) { /* noop */ }

        try {
            const logRes = await callBridge("get_log_path");
            if (logRes.success) {
                $("dataDirPath").textContent = String(logRes.path).replace(/[\\/]logs[\\/]locforge\.log$/, "");
                $("dataDirPath").title = logRes.path;
            }
        } catch (e) { /* noop */ }
    }

    async function save() {
        try {
            const res = await callBridge("update_settings", JSON.stringify({
                preview_line_limit: parseInt($("previewLimitInput").value, 10) || 100,
                auto_save_project: $("autoSaveProject").checked,
                continue_last_project: $("continueLastProject").checked,
            }));
            if (!res.success) { showError(res.error); return; }
            toast("success", "تنظیمات ذخیره شد.");
        } catch (e) { showError(String(e)); }
    }

    async function browseRoot() {
        try {
            const picked = await callBridge("ws_browse_projects_root");
            if (!picked.success) { showError(picked.error); return; }
            if (picked.cancelled) return;
            const res = await callBridge("ws_set_projects_root", picked.path);
            if (!res.success) { showError(res.error); return; }
            $("projectsRootPath").textContent = res.projects_root;
            toast("success", "مسیر پیش‌فرض پروژه‌های جدید تغییر کرد.");
        } catch (e) { showError(String(e)); }
    }

    return { init, loadSettingsPage };
})();
