/* LocForge — projects.js: مدیریت پروژه‌ها (فهرست، باز کردن، تغییر نام، حذف، ذخیره). */

window.Projects = (function () {

    function init() {
        $("newProjectButton").addEventListener("click", () => window.Start.openNewProjectModal());
        $("openProjectButton").addEventListener("click", openProjectDialog);
        $("quickSaveProjectButton").addEventListener("click", () => window.Workspace.saveProject());
        $("saveAsProjectButton").addEventListener("click", saveAs);
        $("renameProjectButton").addEventListener("click", rename);
        $("deleteCurrentProjectButton").addEventListener("click", deleteCurrent);
        $("closeProjectButton").addEventListener("click", closeProject);
        $("refreshProjectsButton").addEventListener("click", loadProjectsPage);
    }

    function $(id) { return document.getElementById(id); }

    /* ---------------------------------------------- page render */
    async function loadProjectsPage() {
        renderCurrentProject();
        try {
            const res = await callBridge("ws_recent");
            if (!res.success) { showError(res.error); return; }
            renderList(res.projects || []);
        } catch (e) { showError(String(e)); }
    }

    function renderCurrentProject() {
        const badge = $("currentProjectBadge");
        const body = $("currentProjectBody");
        const ws = LF.state.ws;

        document.querySelectorAll("#currentProjectActions .btn").forEach((b) => (b.disabled = !ws.hasProject));

        if (!ws.hasProject) {
            badge.className = "badge gray";
            badge.textContent = "بدون پروژه";
            body.innerHTML = '<div class="subtitle">پروژه‌ای باز نیست؛ از دکمه‌های بالا پروژه‌ای بساز یا باز کن.</div>';
            return;
        }

        badge.className = "badge green";
        badge.textContent = "باز: " + ws.name;

        const agg = ws.statistics;
        body.innerHTML =
            '<div class="setting-row"><span>نام پروژه</span><span class="subtitle"><b>' + escapeHtml(ws.name) + "</b></span></div>" +
            '<div class="setting-row"><span>مسیر</span><span class="subtitle num" style="max-width:420px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + escapeHtml(ws.path) + "</span></div>" +
            '<div class="setting-row"><span>فایل‌ها</span><span class="subtitle">' + toFa(ws.files.length) + " فایل</span></div>" +
            '<div class="setting-row"><span>خطوط قابل ترجمه</span><span class="subtitle">' + toFa(agg.total || 0) + " خط — " + toFa(agg.translated || 0) + " ترجمه‌شده (" + toFa(Math.round(agg.percent || 0)) + "٪)</span></div>" +
            '<div class="setting-row"><span>آخرین به‌روزرسانی</span><span class="subtitle num">' + escapeHtml(ws.updatedAt || "—") + "</span></div>";
    }

    function renderList(projects) {
        const box = $("projectsList");
        if (!projects.length) {
            box.innerHTML =
                '<div class="empty"><div class="empty-icon"><svg><use href="#i-briefcase"/></svg></div>' +
                "هنوز پروژه‌ای ساخته نشده است.<br>اولین پروژه‌ات را بساز!" +
                '<div style="margin-top:12px"><button class="btn primary sm" id="emptyNewProjectBtn">پروژه جدید</button></div></div>';
            const btn = document.getElementById("emptyNewProjectBtn");
            if (btn) btn.addEventListener("click", () => window.Start.openNewProjectModal());
            return;
        }

        const frag = document.createDocumentFragment();
        projects.forEach((p) => {
            const stats = p.statistics || {};
            const isCurrent = LF.state.ws.hasProject && LF.state.ws.path &&
                LF.state.ws.path.replace(/\\/g, "/").endsWith(String(p.path || "x").replace(/\\/g, "/").replace("/project.json", ""));
            const row = document.createElement("div");
            row.className = "project-row" + (isCurrent ? " current" : "");
            const filesLabel = p.files_count != null
                ? toFa(p.files_count) + " فایل"
                : (p.kind === "legacy" ? "پروژه قدیمی (تک‌فایلی)" : "—");
            row.innerHTML =
                '<div class="pr-icon"><svg><use href="#i-briefcase"/></svg></div>' +
                '<div class="pr-main">' +
                    '<div class="pr-name">' + escapeHtml(p.name || "—") +
                        (isCurrent ? '<span class="badge green">فعال</span>' : "") +
                        (p.exists === false ? '<span class="badge red">فایل پیدا نشد</span>' : "") +
                    "</div>" +
                    '<div class="pr-sub">' + filesLabel + " • " +
                        toFa(stats.total || 0) + " خط • " + toFa(stats.translated || 0) + " ترجمه‌شده • " +
                        'آخرین باز شدن: ' + escapeHtml(shortTime(p.last_opened || p.updated_at)) +
                    "</div>" +
                "</div>" +
                '<div class="pr-progress">' +
                    '<div class="progress"><span style="width:' + (stats.percent || 0) + '%"></span></div>' +
                    '<div class="fp-text"><span>' + toFa(Math.round(stats.percent || 0)) + "٪ پیشرفت</span></div>" +
                "</div>" +
                '<div class="pr-actions">' +
                    '<button class="btn sm" data-act="open">باز کردن</button>' +
                    '<button class="icon-btn danger" data-act="delete" title="حذف پروژه"><svg><use href="#i-trash"/></svg></button>' +
                "</div>";

            row.querySelector('[data-act="open"]').addEventListener("click", () => openByPath(p));
            row.querySelector('[data-act="delete"]').addEventListener("click", () => deleteByPath(p));
            frag.appendChild(row);
        });
        box.innerHTML = "";
        box.appendChild(frag);
    }

    function shortTime(iso) {
        if (!iso) return "—";
        return iso.replace("T", " ");
    }

    /* ---------------------------------------------- actions */
    async function openProjectDialog() {
        try {
            const picked = await callBridge("ws_browse_project");
            if (!picked.success) { showError(picked.error); return; }
            if (picked.cancelled) return;
            await openByPath({ path: picked.path });
        } catch (e) { showError(String(e)); }
    }

    async function openByPath(p) {
        try {
            const res = await callBridge("ws_open_project", p.path);
            if (!res.success) { showError(res.error); return; }
            window.Workspace.applyWsState(res);
            if (res.imported) {
                toast("success", "پروژه قدیمی به فضای کاری جدید منتقل شد و همه ترجمه‌ها حفظ شدند.");
            } else {
                toast("success", "پروژه «" + res.project.name + "» باز شد.");
            }
            navigate("dashboard");
            window.Start.hide();
        } catch (e) { showError(String(e)); }
    }

    async function rename() {
        if (!LF.state.ws.hasProject) { showWarn("پروژه‌ای باز نیست."); return; }
        const name = await promptDialog({
            title: "تغییر نام پروژه",
            subtitle: "فقط نام نمایشی پروژه تغییر می‌کند؛ پوشه و داده‌ها دست‌نخورده می‌مانند.",
            value: LF.state.ws.name,
            placeholder: "نام جدید پروژه",
            okLabel: "تغییر نام",
        });
        if (!name) return;
        try {
            const res = await callBridge("ws_rename", name);
            if (!res.success) { showError(res.error); return; }
            toast("success", "پروژه به «" + res.name + "» تغییر نام یافت.");
            await window.Workspace.refreshFromCore();
            renderCurrentProject();
        } catch (e) { showError(String(e)); }
    }

    async function saveAs() {
        if (!LF.state.ws.hasProject) { showWarn("پروژه‌ای باز نیست."); return; }
        const name = await promptDialog({
            title: "ذخیره با نام جدید",
            subtitle: "یک کپی کامل و مستقل از پروژه فعلی ساخته می‌شود.",
            value: LF.state.ws.name + " - کپی",
            placeholder: "نام پروژه جدید",
            okLabel: "ساخت کپی",
        });
        if (!name) return;
        try {
            const res = await callBridge("ws_save_as", name);
            if (!res.success) { showError(res.error); return; }
            toast("success", "کپی مستقل ساخته شد: " + res.name);
            loadProjectsPage();
        } catch (e) { showError(String(e)); }
    }

    async function deleteCurrent() {
        if (!LF.state.ws.hasProject) { showWarn("پروژه‌ای باز نیست."); return; }
        await deleteByPath({
            path: LF.state.ws.path + "/project.json",
            name: LF.state.ws.name,
        });
    }

    async function deleteByPath(p) {
        const sure = await confirmDialog({
            title: "حذف پروژه",
            subtitle: "این عملیات بازگشت‌پذیر نیست.",
            text: 'پروژه «' + (p.name || shortPath(p.path)) +
                "» به‌همراه همه فایل‌ها و ترجمه‌های ذخیره‌شده‌اش از دیسک حذف شود؟ فایل‌های اصلی بازی دست‌نخورده می‌مانند.",
            yesLabel: "بله، حذف کامل",
        });
        if (!sure) return;
        try {
            const res = await callBridge("ws_delete_project", p.path, true);
            if (!res.success) { showError(res.error); return; }
            toast("success", "پروژه حذف شد.");
            await window.Workspace.refreshFromCore();
            loadProjectsPage();
            // LF-BUG-021: only return to the Start screen when the deleted
            // project was the OPEN one (the core closed it) — deleting some
            // OTHER project must not kick the user out of their workspace.
            if (!LF.state.ws.hasProject) {
                window.Start.show();
            }
        } catch (e) { showError(String(e)); }
    }

    async function closeProject() {
        try {
            const res = await callBridge("ws_close");
            if (!res.success) { showError(res.error); return; }
            await window.Workspace.refreshFromCore();
            window.Start.show();
        } catch (e) { showError(String(e)); }
    }

    return { init, loadProjectsPage, openByPath, renderCurrentProject };
})();
