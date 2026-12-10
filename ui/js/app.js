/* LocForge — app.js: اتصال QWebChannel، روتینگ صفحات، سیم‌کشی سیگنال‌ها، بوت‌استرپ. */

const PAGE_TITLES = {
    dashboard: "داشبورد",
    files: "فایل‌های پروژه",
    editor: "ویرایشگر ترجمه",
    batch: "ترجمه گروهی",
    exportpage: "خروجی و بازسازی",
    ai: "سرویس‌های هوش مصنوعی",
    projects: "مدیریت پروژه‌ها",
    settings: "تنظیمات برنامه",
    logs: "گزارش عملیات",
};

/* صفحه‌هایی که پروژه باز لازم دارند */
const WORKSPACE_PAGES = { dashboard: 1, files: 1, editor: 1, batch: 1, exportpage: 1 };

function navigate(name) {
    // حالت «فقط تنظیمات»: از صفحه شروع، هیچ صفحه دیگری در دسترس نیست
    if (LF.state.soloPage && name !== LF.state.soloPage) name = LF.state.soloPage;

    // صفحه‌های وابسته به پروژه: اگر پروژه باز نیست، به داشبورد خالی برگرد.
    // مقصد باید «قبل» از تغییر کلاس‌ها مشخص شود وگرنه دو صفحه همزمان فعال
    // می‌شوند و رابط کاربری می‌پرد.
    if (WORKSPACE_PAGES[name] && !LF.state.ws.hasProject) name = "dashboard";

    document.querySelectorAll(".page").forEach((p) => p.classList.remove("active"));
    const page = document.getElementById("page-" + name);
    if (page) page.classList.add("active");

    document.querySelectorAll(".nav button").forEach((b) =>
        b.classList.toggle("active", b.dataset.page === name)
    );
    LF.state.currentPage = name;
    $("currentPageTitle").textContent = PAGE_TITLES[name] || "";

    // هر صفحه از بالای صفحه شروع شود؛ اسکرول صفحه قبلی منتقل نشود
    const content = document.querySelector(".content");
    if (content) content.scrollTop = 0;

    navigateEnterHandlers(name);
    hideMessages();
}

function navigateEnterHandlers(name) {
    if (name === "ai") window.AiSettings && window.AiSettings.loadProviderPage();
    if (name === "projects") window.Projects && window.Projects.loadProjectsPage();
    if (name === "settings") window.SettingsPage && window.SettingsPage.loadSettingsPage();
    if (name === "logs") window.Logs && window.Logs.loadLogs();
    if (name === "files") window.Workspace && window.Workspace.renderFilesPage();
    if (name === "editor") {
        window.Workspace && window.Workspace.renderEditorPageVisibility();
        window.Editor && window.Editor.refreshStats();
    }
    if (name === "batch") window.Batch && window.Batch.renderPage();
    if (name === "exportpage") window.ExportPage && window.ExportPage.renderPage();
    if (name === "dashboard") window.Workspace && window.Workspace.renderDashboard();
}

/* ------------------------------------------------ bridge connection */
async function connectToPython() {
    const statusLabel = $("connectionStatus");
    const card = $("connectionCard");

    if (typeof QWebChannel === "undefined" || typeof qt === "undefined") {
        statusLabel.textContent = "پیش‌نمایش مرورگر — هسته متصل نیست";
        return;
    }

    new QWebChannel(qt.webChannelTransport, async (channel) => {
        LF.bridge = channel.objects.bridge;
        LF.connected = true;
        statusLabel.textContent = "متصل به هسته Python";
        card.classList.add("connected");
        window.Start.setConnected(true);

        wireSignals();
        initModules();

        // وضعیت فضای کاری از هسته (شامل ادامه نشست قبلی)
        try {
            const state = await callBridge("ws_get_state");
            if (state.success) window.Workspace.applyWsState(state);
        } catch (e) { /* noop */ }
        // همیشه با صفحه شروع شروع کن؛ کاربر ادامه می‌دهد یا پروژه جدید می‌سازد
        window.Start.show();
    });
}

function wireSignals() {
    LF.bridge.operationLog.connect((level, message) => {
        window.Logs && window.Logs.appendLive(level, message);
        // log هسته به «فعالیت‌های اخیر» داشبورد هم می‌رود
    });
    LF.bridge.aiProgress.connect((done, total) => {
        window.Editor && window.Editor.onAiProgress(done, total);
        window.Batch && window.Batch.onProgress(done, total);
    });
    LF.bridge.aiBatchStarted.connect((idx, total, ids) => {
        window.Editor && window.Editor.onAiBatchStarted(idx, total, ids);
        window.Batch && window.Batch.onBatchStarted(idx, total, ids);
    });
    LF.bridge.aiBatchDone.connect((idx, total) => {
        window.Editor && window.Editor.onAiBatchDone(idx, total);
        window.Batch && window.Batch.onBatchDone(idx, total);
    });
    LF.bridge.aiSegmentResult.connect((id, translated, error) => {
        window.Editor && window.Editor.onAiSegmentResult(id, translated, error);
        window.Batch && window.Batch.onSegmentResult(id, translated, error);
    });
    LF.bridge.aiFinished.connect((summaryJson) => window.Editor && window.Editor.onAiFinished(summaryJson));
    LF.bridge.aiFailed.connect((message) => window.Editor && window.Editor.onAiFailed(message));
    // LF-BUG-019: aiCancelled was dead on the Python side and is removed;
    // guard the connection so a missing signal can never break wiring.
    if (LF.bridge.aiCancelled) {
        LF.bridge.aiCancelled.connect(() => {
            LF.state.aiRunning = false;
            window.Editor && window.Editor.setAiButtons(false);
        });
    }
    // LF-BUG-029: the native menu (File→Open) changes the project WITHOUT
    // a JS round trip — the bridge pushes the new state here.
    if (LF.bridge.workspaceChanged) {
        LF.bridge.workspaceChanged.connect((stateJson) => {
            try {
                const state = JSON.parse(stateJson);
                if (state && window.Workspace) window.Workspace.applyWsState(state);
            } catch (e) { /* malformed payload — ignore */ }
        });
    }
}

function initModules() {
    window.Editor && window.Editor.init();
    window.Batch && window.Batch.init();
    window.ExportPage && window.ExportPage.init();
    window.Workspace && window.Workspace.init();
    window.AiSettings && window.AiSettings.init();
    window.Projects && window.Projects.init();
    window.SettingsPage && window.SettingsPage.init();
    window.Logs && window.Logs.init();
    window.Start && window.Start.init();
}

/* ------------------------------------------------ shortcuts */
document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (LF.state.ws.hasProject) window.Workspace.saveProject();
    }
    if (e.key === "Escape") {
        // مودال‌های Promise-محور (تأیید/ورودی) مدیریت Escape خودشان را دارند؛
        // اینجا فقط مودال‌های ساده بسته می‌شوند تا Promise معلق نماند.
        document.querySelectorAll(".modal-backdrop.open").forEach((m) => {
            if (m.id !== "modalCreating" && m.id !== "modalConfirm" && m.id !== "modalPrompt") {
                m.classList.remove("open");
            }
        });
    }
});

/* ------------------------------------------------ boot */
function $(id) { return document.getElementById(id); }

document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".nav button[data-page]").forEach((b) =>
        b.addEventListener("click", () => navigate(b.dataset.page))
    );
    $("backToStartButton").addEventListener("click", async () => {
        // رفتن به صفحه شروع؛ پروژه باز می‌ماند (بدون بستن) تا از همان‌جا «ادامه» بزند
        window.Start.show();
    });
    $("soloBackButton").addEventListener("click", () => {
        // خروج از حالت «فقط تنظیمات» و برگشت به صفحه شروع
        window.Start.show();
    });
    connectToPython();
});
