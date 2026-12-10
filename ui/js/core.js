/* LocForge — core.js: shared state, helpers, bridge caller, toasts, modals.
   همه ماژول‌های دیگر به این فایل وابسته‌اند. */

window.LF = {
    bridge: null,
    connected: false,
    state: {
        // وضعیت فضای کاری (پروژه باز)
        ws: {
            hasProject: false,
            name: "",
            path: "",
            files: [],
            activeFileId: null,
            statistics: { total: 0, translated: 0, failed: 0, pending: 0, percent: 0, files: 0 },
        },
        // فایل فعال در ویرایشگر
        file: {
            id: null,
            name: "",
            metadata: null,
            segments: [],
            segmentsById: {},
        },
        selectedId: null,
        filterStatus: "all",
        searchQuery: "",
        aiRunning: false,
        statistics: { total: 0, translated: 0, pending: 0, failed: 0, percent: 0 },
        currentPage: "dashboard",
        startState: null,
        // حالت «فقط تنظیمات» از صفحه شروع؛ null یعنی غیرفعال
        soloPage: null,
    },
};

const FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹";

function toFa(value) {
    return String(value).replace(/\d/g, (d) => FA_DIGITS[Number(d)]);
}

function formatSize(bytes) {
    if (bytes < 1024) return toFa(bytes) + " بایت";
    if (bytes < 1024 * 1024) return toFa((bytes / 1024).toFixed(1)) + " کیلوبایت";
    return toFa((bytes / 1024 / 1024).toFixed(2)) + " مگابایت";
}

let _escDiv = null;
function escapeHtml(text) {
    // یک گره مشترک: ساختن div جدید برای هر فراخوانی، هنگام رندر فهرست‌های
    // چندصدردیفه‌ای فشار DOM/GC می‌گذارد.
    if (!_escDiv) _escDiv = document.createElement("div");
    _escDiv.textContent = text == null ? "" : String(text);
    return _escDiv.innerHTML;
}

function shortPath(path) {
    if (!path) return "—";
    const parts = String(path).split(/[\\/]/);
    return parts.slice(-1)[0] || path;
}

/* ------------------------------------------------ Promise bridge caller */
function callBridge(method, ...args) {
    return new Promise((resolve, reject) => {
        if (!LF.bridge) {
            reject(new Error("اتصال به هسته برنامه برقرار نیست."));
            return;
        }
        try {
            LF.bridge[method](...args, (response) => {
                try {
                    const data = JSON.parse(response);
                    resolve(data);
                } catch (e) {
                    reject(new Error("پاسخ نامعتبر از هسته برنامه: " + e));
                }
            });
        } catch (e) {
            reject(e);
        }
    });
}

/* ------------------------------------------------------- toasts */
const TOAST_ICONS = {
    success: '<svg><use href="#i-check-circle"/></svg>',
    error: '<svg><use href="#i-alert"/></svg>',
    warning: '<svg><use href="#i-alert"/></svg>',
    info: '<svg><use href="#i-info"/></svg>',
};

function toast(kind, message, ttl) {
    const zone = document.getElementById("toastZone");
    if (!zone) return;
    const node = document.createElement("div");
    node.className = "toast " + kind;
    node.innerHTML =
        '<span class="t-ico">' + (TOAST_ICONS[kind] || TOAST_ICONS.info) + "</span>" +
        '<span class="t-text">' + escapeHtml(message) + "</span>";
    zone.appendChild(node);
    setTimeout(() => {
        node.style.transition = "opacity .3s, transform .3s";
        node.style.opacity = "0";
        node.style.transform = "translateY(6px)";
        setTimeout(() => node.remove(), 320);
    }, ttl || (kind === "error" ? 7000 : 4200));
}

function showError(message) {
    const box = document.getElementById("error");
    if (box) {
        box.textContent = message;
        box.style.display = "block";
    }
    toast("error", message);
}

function showOk(message) {
    toast("success", message);
}

function showWarn(message) {
    const box = document.getElementById("warningStatus");
    if (box) {
        box.textContent = message;
        box.style.display = "block";
        setTimeout(() => { if (box.textContent === message) box.style.display = "none"; }, 6500);
    }
    toast("warning", message);
}

function hideMessages() {
    const e = document.getElementById("error");
    const w = document.getElementById("warningStatus");
    const o = document.getElementById("confirmationStatus");
    if (e) e.style.display = "none";
    if (w) w.style.display = "none";
    if (o) o.style.display = "none";
}

/* ------------------------------------------------------- modals */
function openModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("open");
}

function closeModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
}

/* تأیید عمومی — Promise-based */
function confirmDialog({ title, subtitle, text, yesLabel, icon }) {
    return new Promise((resolve) => {
        const backdrop = document.getElementById("modalConfirm");
        document.getElementById("confirmTitle").textContent = title || "تأیید";
        document.getElementById("confirmSubtitle").textContent = subtitle || "این عملیات بازگشت‌پذیر نیست.";
        document.getElementById("confirmText").textContent = text || "";
        document.getElementById("confirmYesButton").textContent = yesLabel || "بله، انجام بده";
        document.querySelector("#modalConfirm .m-ico").className =
            "m-ico " + (icon === "blue" ? "blue" : "red");

        const yes = document.getElementById("confirmYesButton");
        const onKey = (e) => { if (e.key === "Escape") cleanup(false); };
        const cleanup = (result) => {
            closeModal("modalConfirm");
            yes.onclick = null;
            backdrop.onclick = null;
            document.removeEventListener("keydown", onKey, true);
            resolve(result);
        };
        yes.onclick = () => cleanup(true);
        backdrop.onclick = (e) => {
            if (e.target === backdrop) cleanup(false);
        };
        // Escape = انصراف؛ در هر حالتی Promise باید حل شود
        document.addEventListener("keydown", onKey, true);
        openModal("modalConfirm");
    });
}

/* ورودی متنی عمومی — Promise-based؛ خروجی: string | null */
function promptDialog({ title, subtitle, placeholder, value, okLabel }) {
    return new Promise((resolve) => {
        const backdrop = document.getElementById("modalPrompt");
        const input = document.getElementById("promptInput");
        const errorBox = document.getElementById("promptError");
        document.getElementById("promptTitle").textContent = title || "ورودی";
        document.getElementById("promptSubtitle").textContent = subtitle || "";
        input.placeholder = placeholder || "";
        input.value = value || "";
        errorBox.style.display = "none";

        const ok = document.getElementById("promptOkButton");
        const onKey = (e) => { if (e.key === "Escape") cleanup(null); };
        const cleanup = (result) => {
            closeModal("modalPrompt");
            ok.onclick = null;
            input.onkeydown = null;
            backdrop.onclick = null;
            document.removeEventListener("keydown", onKey, true);
            resolve(result);
        };
        ok.onclick = () => {
            const value = input.value.trim();
            if (!value) {
                errorBox.textContent = "این مقدار نمی‌تواند خالی باشد.";
                errorBox.style.display = "block";
                return;
            }
            cleanup(value);
        };
        input.onkeydown = (e) => {
            if (e.key === "Enter") ok.click();
        };
        backdrop.onclick = (e) => {
            if (e.target === backdrop) cleanup(null);
        };
        // Escape = انصراف؛ در هر حالتی Promise باید حل شود
        document.addEventListener("keydown", onKey, true);
        openModal("modalPrompt");
        setTimeout(() => input.focus(), 60);
    });
}

/* بستن مودال‌ها با دکمه‌های data-close-modal */
document.addEventListener("click", (e) => {
    const target = e.target.closest("[data-close-modal]");
    if (target) closeModal(target.getAttribute("data-close-modal"));
});

/* ------------------------------------------------ estado file status */
function statusBadgeFa(status) {
    if (status === "translated") return "ترجمه‌شده";
    if (status === "failed") return "ناموفق";
    if (status === "pending") return "در انتظار";
    return status;
}

function fileStatusBadge(fileStats) {
    if (!fileStats || !fileStats.total) return "بدون تحلیل";
    if (fileStats.pending === 0 && fileStats.failed === 0) return "ترجمه کامل";
    if (fileStats.translated > 0) return "در حال ترجمه";
    return "آماده ترجمه";
}
