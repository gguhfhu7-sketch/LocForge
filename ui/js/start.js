/* LocForge — start.js: صفحه شروع؛ ساخت پروژه فقط با نام، باز کردن، اخیر، ادامه کار. */

window.Start = (function () {

    function init() {
        $("startNewProjectButton").addEventListener("click", openNewProjectModal);
        $("startOpenProjectButton").addEventListener("click", openExisting);
        $("startSettingsButton").addEventListener("click", openSettingsSolo);
        $("startRefreshProjects").addEventListener("click", renderRecent);
        $("newProjectNameInput").addEventListener("keydown", (e) => {
            if (e.key === "Enter") createProject();
        });
        $("newProjectNameInput").addEventListener("input", () => {
            $("newProjectError").style.display = "none";
        });
        $("createProjectButton").addEventListener("click", createProject);
    }

    function $(id) { return document.getElementById(id); }

    /* ---------------------------------------------- show / hide */
    function show() {
        // برگشت به صفحه شروع همیشه حالت «فقط تنظیمات» را می‌بندد
        LF.state.soloPage = null;
        const shell = $("appShell");
        if (shell) shell.classList.remove("solo-settings");
        $("appShell").style.display = "none";
        $("startScreen").style.display = "flex";
        renderStart();
    }

    function hide() {
        $("startScreen").style.display = "none";
        $("appShell").style.display = "flex";
    }

    function enterShell() {
        hide();
        LF.state.soloPage = null;
        $("appShell").classList.remove("solo-settings");
        navigate("dashboard");
    }

    /* تنظیمات از صفحه شروع: فقط صفحه تنظیمات باز می‌شود؛ سایدبار و بقیه
       صفحه‌ها در دسترس نیستند و دکمه بازگشت به صفحه شروع نمایش داده می‌شود. */
    function openSettingsSolo() {
        hide();
        LF.state.soloPage = "settings";
        $("appShell").classList.add("solo-settings");
        navigate("settings");
    }

    async function renderStart() {
        try {
            const res = await callBridge("get_start_state");
            if (!res.success) return;
            LF.state.startState = res;
            renderResume(res.resume);
            renderRecent();
        } catch (e) { /* start page renders anyway */ }
    }

    function renderResume(resume) {
        const box = $("startResumeBox");
        if (!resume) { box.style.display = "none"; return; }
        box.style.display = "flex";
        box.className = "start-resume anim-in";
        const stats = resume.statistics || {};
        box.innerHTML =
            '<div class="rs-icon"><svg style="width:19px;height:19px"><use href="#i-play"/></svg></div>' +
            '<div class="rs-body"><b>ادامه «' + escapeHtml(resume.name) + "»</b>" +
            "<span>" + toFa(resume.files_count || 0) + " فایل • " +
            toFa(stats.translated || 0) + " از " + toFa(stats.total || 0) +
            " خط ترجمه‌شده (" + toFa(stats.percent || 0) + "٪) — دقیقاً از همان‌جا که ماندی ادامه بده.</span></div>";
        box.onclick = resumeProject;
    }

    async function resumeProject() {
        const resume = LF.state.startState && LF.state.startState.resume;
        if (!resume) return;
        try {
            const res = await callBridge("ws_open_project", resume.path);
            if (!res.success) { showError(res.error); return; }
            window.Workspace.applyWsState(res);
            hide();
            navigate("dashboard");
            toast("success", "ادامه کار روی «" + res.project.name + "» از آخرین وضعیت.");
        } catch (e) { showError(String(e)); }
    }

    /* ---------------------------------------------- recent projects */
    async function renderRecent() {
        const section = $("startRecentSection");
        const grid = $("startProjectsGrid");
        try {
            const res = await callBridge("ws_recent");
            if (!res.success) return;
            const projects = (res.projects || []).slice(0, 6);
            if (!projects.length) {
                section.style.display = "none";
                return;
            }
            section.style.display = "block";
            grid.innerHTML = "";
            projects.forEach((p) => {
                const stats = p.statistics || {};
                const card = document.createElement("div");
                card.className = "project-card anim-in";
                card.innerHTML =
                    '<div class="pc-icon"><svg style="width:18px;height:18px"><use href="#i-briefcase"/></svg></div>' +
                    '<div style="min-width:0">' +
                        '<div class="pc-name">' + escapeHtml(p.name || "—") +
                            (p.exists === false ? ' <span class="badge red">فایل پیدا نشد</span>' : "") +
                        "</div>" +
                        '<div class="pc-meta">' + toFa(p.files_count != null ? p.files_count : (p.kind === "legacy" ? 1 : 0)) +
                            " فایل • " + toFa(stats.translated || 0) + "/" + toFa(stats.total || 0) + " خط (" +
                            toFa(Math.round(stats.percent || 0)) + "٪)" +
                        "</div>" +
                        '<div class="pc-meta num">' + escapeHtml((p.last_opened || p.updated_at || "").replace("T", " ")) + "</div>" +
                    "</div>";
                card.addEventListener("click", () => window.Projects.openByPath(p));
                grid.appendChild(card);
            });
        } catch (e) { section.style.display = "none"; }
    }

    /* ---------------------------------------------- new project modal */
    function openNewProjectModal() {
        $("newProjectNameInput").value = "";
        $("newProjectError").style.display = "none";
        $("newProjectPathHint").textContent =
            "پوشه پروژه داخل «" + (LF.state.ws.projectsRoot || "مسیر پیش‌فرض پروژه‌ها") + "» ساخته می‌شود (قابل تغییر در تنظیمات).";
        openModal("modalNewProject");
        setTimeout(() => $("newProjectNameInput").focus(), 60);
    }

    async function createProject() {
        const input = $("newProjectNameInput");
        const name = input.value.trim();
        const errBox = $("newProjectError");
        if (!name) {
            errBox.textContent = "نام پروژه الزامی است؛ فقط همین یک چیز از تو می‌خواهیم!";
            errBox.style.display = "block";
            return;
        }
        closeModal("modalNewProject");
        openModal("modalCreating");
        try {
            const res = await callBridge("ws_create_project", name);
            if (!res.success) {
                closeModal("modalCreating");
                errBox.textContent = res.error;
                errBox.style.display = "block";
                openModal("modalNewProject");
                return;
            }
            window.Workspace.applyWsState(res);
            closeModal("modalCreating");
            hide();
            navigate("dashboard");
            toast("success", "پروژه «" + res.project.name + "» ساخته شد؛ حالا فایل‌هایت را اضافه کن.");
            // ورود مستقیم به صفحه فایل‌ها — فقط اگر کاربر همان‌جا منتظر مانده باشد؛
            // اگر خودش صفحه دیگری را باز کرده، اجبار برای پرش نداریم.
            setTimeout(() => {
                if (LF.state.currentPage === "dashboard" && !LF.state.soloPage) navigate("files");
            }, 250);
        } catch (e) {
            closeModal("modalCreating");
            showError(String(e));
        }
    }

    async function openExisting() {
        try {
            const picked = await callBridge("ws_browse_project");
            if (!picked.success) { showError(picked.error); return; }
            if (picked.cancelled) return;
            const res = await callBridge("ws_open_project", picked.path);
            if (!res.success) { showError(res.error); return; }
            window.Workspace.applyWsState(res);
            hide();
            navigate("dashboard");
            toast(res.imported ? "warning" : "success",
                res.imported
                    ? "پروژه قدیمی به فضای کاری جدید منتقل شد؛ همه ترجمه‌ها حفظ شدند."
                    : "پروژه «" + res.project.name + "» باز شد.");
        } catch (e) { showError(String(e)); }
    }

    function setConnected(connected) {
        const dot = $("startDot");
        const label = $("startConnectionStatus");
        if (!dot || !label) return;
        dot.style.background = connected ? "var(--green)" : "var(--amber)";
        dot.style.boxShadow = connected ? "0 0 8px rgba(52,211,153,.8)" : "none";
        label.textContent = connected
            ? "اتصال به هسته Python برقرار است"
            : "در حال اتصال به هسته برنامه...";
    }

    return { init, show, hide, enterShell, openSettingsSolo, openNewProjectModal, setConnected, renderRecent };
})();
