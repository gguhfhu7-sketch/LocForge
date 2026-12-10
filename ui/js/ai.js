/* LocForge — ai.js: سرویس‌های هوش مصنوعی (کلید، مدل، تست اتصال). */

window.AiSettings = (function () {

    function init() {
        $("saveApiKeyButton").addEventListener("click", saveKey);
        $("deleteApiKeyButton").addEventListener("click", deleteKey);
        $("saveAiSettingsButton").addEventListener("click", saveSettings);
        $("testConnectionButton").addEventListener("click", testConnection);
        $("refreshModelsButton").addEventListener("click", listModels);
        $("toggleKeyVisibility").addEventListener("click", toggleKeyVisibility);
        $("aiModelInput").addEventListener("change", () => {
            $("modelList").innerHTML = "";
        });
    }

    function toggleKeyVisibility() {
        const input = $("apiKeyInput");
        const button = $("toggleKeyVisibility");
        const willHide = input.type === "text";   // الان نمایان است → پنهان می‌کنیم
        input.type = willHide ? "password" : "text";
        const icon = $("toggleKeyIcon");
        if (icon) icon.setAttribute("href", willHide ? "#i-eye" : "#i-eye-off");
        button.classList.toggle("active", willHide);
        button.title = willHide ? "نمایش کلید" : "پنهان کردن کلید";
        input.focus();
    }

    function $(id) { return document.getElementById(id); }

    function setBadge(id, ok, textOk, textBad) {
        const el = $(id);
        el.className = "badge " + (ok ? "green" : "orange");
        el.textContent = ok ? textOk : textBad;
    }

    async function loadProviderPage() {
        try {
            const res = await callBridge("get_ai_settings");
            if (!res.success) { showError(res.error); return; }
            const keyring = res.keyring_available;
            const keyringEl = $("keyringStatus");
            keyringEl.className = "badge " + (keyring ? "green" : "orange");
            keyringEl.textContent = keyring ? "ذخیره امن فعال (keyring)" : "keyring در دسترس نیست — کلید فقط در حافظه";

            const current = res.current || {};
            $("aiModelInput").value = current.model || "";
            $("aiBaseUrlInput").value = current.base_url || "";
            $("aiBatchSize").value = current.batch_size || 40;
            $("aiMaxRetries").value = current.max_retries != null ? current.max_retries : 2;
            $("aiTemperature").value = current.temperature != null ? current.temperature : 0.3;
            $("aiTimeout").value = current.timeout || 60;
            $("aiSystemPrompt").value = current.system_prompt || "";
            $("promptHint").style.display = current.system_prompt ? "none" : "block";

            const has = res.has_key || {};
            const previews = res.key_preview || {};
            const provider = current.provider || "openai";
            const preview = previews[provider] || "";
            setBadge("apiKeyState", !!has[provider],
                preview ? "کلید ذخیره‌شده: " + preview : "کلید ذخیره‌شده: دارد",
                "کلید ذخیره‌شده: ندارد");

            // وضعیت کلید در صفحه ترجمه گروهی هم تازه شود
            window.Batch && window.Batch.renderPage && LF.state.currentPage === "batch" && window.Batch.renderPage();
        } catch (e) { showError(String(e)); }
    }

    async function saveKey() {
        const key = $("apiKeyInput").value.trim();
        if (!key) { showWarn("اول کلید API را وارد کن."); return; }
        try {
            const res = await callBridge("save_api_key", "openai", key);
            if (!res.success) { showError(res.error); return; }
            $("apiKeyInput").value = "";
            toast(res.memory_only ? "warning" : "success", res.message);
            loadProviderPage();
        } catch (e) { showError(String(e)); }
    }

    async function deleteKey() {
        try {
            const res = await callBridge("delete_api_key", "openai");
            if (!res.success) { showError(res.error); return; }
            toast("success", res.message);
            loadProviderPage();
        } catch (e) { showError(String(e)); }
    }

    async function saveSettings() {
        const payload = {
            model: $("aiModelInput").value.trim(),
            base_url: $("aiBaseUrlInput").value.trim(),
            batch_size: parseInt($("aiBatchSize").value, 10) || 40,
            max_retries: parseInt($("aiMaxRetries").value, 10),
            temperature: parseFloat($("aiTemperature").value),
            timeout: parseInt($("aiTimeout").value, 10) || 60,
            system_prompt: $("aiSystemPrompt").value,
        };
        try {
            const res = await callBridge("update_ai_settings", JSON.stringify(payload));
            if (!res.success) { showError(res.error); return; }
            toast("success", "تنظیمات هوش مصنوعی ذخیره شد.");
            loadProviderPage();
        } catch (e) { showError(String(e)); }
    }

    async function testConnection() {
        const out = $("connectionTestResult");
        out.style.display = "block";
        out.className = "subtitle";
        out.textContent = "در حال تست اتصال...";
        try {
            const res = await callBridge("test_ai_connection");
            if (!res.success) { out.textContent = "خطا: " + res.error; out.style.color = "var(--red)"; return; }
            if (res.ok) {
                out.textContent = "اتصال موفق بود ✔ پاسخ سرویس: " + (res.reply || "");
                out.style.color = "#6ee7b7";
            } else {
                out.textContent = "اتصال ناموفق: " + res.message;
                out.style.color = "#fda4af";
            }
        } catch (e) { out.textContent = String(e); }
    }

    async function listModels() {
        const box = $("modelList");
        box.innerHTML = '<span class="subtitle">در حال دریافت فهرست مدل‌ها...</span>';
        try {
            const res = await callBridge("list_ai_models");
            if (!res.success) { box.innerHTML = ""; showError(res.error); return; }
            if (!res.ok || !(res.models || []).length) {
                box.innerHTML = "";
                showWarn(res.message || "مدلی پیدا نشد.");
                return;
            }
            box.innerHTML = "";
            const current = $("aiModelInput").value.trim();
            res.models.slice(0, 60).forEach((m) => {
                const chip = document.createElement("button");
                chip.className = "model-chip" + (m === current ? " active" : "");
                chip.textContent = m;
                chip.addEventListener("click", () => {
                    $("aiModelInput").value = m;
                    box.querySelectorAll(".model-chip").forEach((c) => c.classList.remove("active"));
                    chip.classList.add("active");
                });
                box.appendChild(chip);
            });
            toast("success", toFa(Math.min(res.models.length, 60)) + " مدل دریافت شد؛ برای انتخاب کلیک کن.");
        } catch (e) {
            box.innerHTML = "";
            showError(String(e));
        }
    }

    return { init, loadProviderPage };
})();
