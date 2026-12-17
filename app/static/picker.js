"use strict";
const element = (id) => document.getElementById(id);
const video = element("scanner-video");
const status = element("scan-status");
const cameraPrompt = "Point the camera at the barcode.";
let run = 0;
let controls;
let stream;

function stopCamera() {
    run++;
    if (status.textContent === cameraPrompt) status.textContent = "";
    controls?.stop();
    controls = undefined;
    stream?.getTracks().forEach((track) => track.stop());
    stream = undefined;
    video.srcObject = null;
    element("camera-panel").hidden = true;
}

function scanValue(value, target) {
    const input = element(target);
    if (!input || !value || value.length > input.maxLength) {
        status.textContent = "Barcode could not be entered. Try another scan or enter the code.";
        stopCamera();
        return;
    }
    input.value = value;
    status.textContent = "";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    advanceScan(input);
    stopCamera();
}

async function nativeScan(target, attempt) {
    if (!window.BarcodeDetector) return false;
    const formats = await BarcodeDetector.getSupportedFormats();
    const supported = ["code_128", "code_39", "ean_13", "ean_8", "upc_a", "upc_e", "qr_code", "data_matrix"]
        .filter((format) => formats.includes(format));
    if (!supported.length || attempt !== run) return false;
    const detector = new BarcodeDetector({ formats: supported });
    video.srcObject = stream;
    await video.play();
    const deadline = performance.now() + (window.ZXingBrowser ? 4_000 : 25_000);
    while (attempt === run && performance.now() < deadline) {
        const [result] = await detector.detect(video);
        if (attempt !== run) return true;
        if (result) {
            scanValue(result.rawValue, target);
            return true;
        }
        await new Promise((resolve) => setTimeout(resolve, 110));
    }
    return attempt !== run;
}

async function camera(target) {
    stopCamera();
    const attempt = run;
    if (!navigator.mediaDevices?.getUserMedia) {
        status.textContent = "Camera access needs HTTPS or localhost. Use manual entry or a paired scanner.";
        return;
    }
    element("camera-panel").hidden = false;
    status.textContent = cameraPrompt;
    try {
        const source = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } } });
        if (attempt !== run) {
            source.getTracks().forEach((track) => track.stop());
            return;
        }
        stream = source;
        try {
            if (await nativeScan(target, attempt)) return;
        } catch {
            // Fall back to ZXing if the native decoder failed.
        }
        // A cancelled scan may have been replaced while native detection was pending.
        if (attempt !== run) return;
        if (!window.ZXingBrowser) throw new Error("Camera decoder unavailable.");
        const reader = new window.ZXingBrowser.BrowserMultiFormatReader();
        const scanner = await reader.decodeFromStream(stream, video, (result) => {
            if (attempt === run && result) scanValue(result.getText(), target);
        });
        if (attempt !== run) scanner.stop();
        else controls = scanner;
    } catch {
        if (attempt !== run) return;
        stopCamera();
        status.textContent = "Camera scanning is unavailable. Use manual entry or a paired scanner.";
    }
}

const themes = ["system", "dark", "light"];
function setTheme(theme) {
    document.documentElement.dataset.theme = theme;
    element("theme").textContent = "Appearance: " + (theme === "system" ? "device" : theme);
}
try {
    const preference = localStorage.getItem("pickplot-theme");
    setTheme(themes.includes(preference) ? preference : "system");
} catch {
    setTheme("system");
}
element("theme").onclick = () => {
    const index = themes.indexOf(document.documentElement.dataset.theme);
    const preference = themes[(index + 1) % themes.length];
    setTheme(preference);
    try { localStorage.setItem("pickplot-theme", preference); } catch {}
};

function advanceScan(input) {
    if (input.reportValidity()) element(input.dataset.next)?.focus();
    else input.focus();
}

function showCheck(input, hint, idle, passed, mismatch, hasValue, matches) {
    const message = !hasValue ? idle : matches ? passed : mismatch;
    if (hint.textContent !== message) hint.textContent = message;
    hint.dataset.check = !hasValue ? "" : matches ? "matched" : "mismatch";
    input.setCustomValidity(hasValue && !matches ? mismatch : "");
    if (hasValue && !matches) input.setAttribute("aria-invalid", "true");
    else input.removeAttribute("aria-invalid");
}

function checkPick(form) {
    const location = form.elements.namedItem("location");
    const item = form.elements.namedItem("item");
    const quantity = form.elements.namedItem("quantity");
    const mode = form.elements.namedItem("mode");
    const reason = form.elements.namedItem("reason");
    const replacements = JSON.parse(form.dataset.replacements);
    const substitute = mode.value === "substitute";
    const short = mode.value === "short";
    const shelf = location.dataset.expected;
    const sku = item.dataset.expected;
    showCheck(location, element("expected-shelf"), "This code is printed on the shelf label: " + shelf,
        "Shelf matched", "Check the shelf label. Expected " + shelf + ".",
        Boolean(location.value), location.value.trim() === shelf);
    showCheck(item, element("expected-item"),
        substitute ? "Approved replacements: " + replacements.join(", ") : "Look for " + sku,
        substitute ? "Approved replacement matched" : "Item matched",
        substitute ? "Scan an approved replacement: " + replacements.join(", ") : "Check the item label. Expected " + sku + ".",
        Boolean(item.value), substitute ? replacements.includes(item.value.trim()) : item.value.trim() === sku);

    const assigned = Number(quantity.max);
    const units = quantity.valueAsNumber;
    showCheck(quantity, element("expected-quantity"),
        short ? "Enter how many you found, including zero." : "Enter " + assigned + " units.",
        short ? (assigned - units) + " missing" : "Quantity matched",
        short ? "Enter a whole number from 0 to " + (assigned - 1) + "." : "Enter exactly " + assigned + " units, or report missing items below.",
        Boolean(quantity.value) || quantity.validity.badInput,
        Number.isInteger(units) && (short ? units >= 0 && units < assigned : units === assigned));

    reason.required = short || substitute;
    reason.setCustomValidity(reason.required && reason.value && !reason.value.trim() ? "Enter a reason." : "");
}

function checkActivePick() {
    const form = element("record-pick");
    if (form) checkPick(form);
}

document.addEventListener("input", (event) => {
    if (event.target.form?.id === "record-pick") checkPick(event.target.form);
});
document.addEventListener("change", (event) => {
    if (event.target.id === "pick-mode") checkPick(event.target.form);
});
document.addEventListener("reset", (event) => {
    if (event.target.id === "record-pick") queueMicrotask(() => checkPick(event.target));
});
document.addEventListener("invalid", (event) => {
    const options = event.target.closest(".pick-options");
    if (options) options.open = true;
}, true);
checkActivePick();

element("stop-camera").onclick = stopCamera;
document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-camera-target]");
    if (button) void camera(button.dataset.cameraTarget);
    const step = event.target.closest("[data-quantity]");
    const quantity = element("pick-quantity");
    if (step && quantity) {
        quantity.value = String(Math.max(0, Math.min(Number(quantity.max), Number(quantity.value) + Number(step.dataset.quantity))));
        quantity.dispatchEvent(new Event("input", { bubbles: true }));
    }
});
document.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.matches("[data-scan-input]") && !event.isComposing) {
        event.preventDefault();
        advanceScan(event.target);
    }
});
document.body.addEventListener("htmx:beforeSwap", stopCamera);
document.body.addEventListener("htmx:afterSwap", () => {
    status.textContent = "";
    checkActivePick();
    const alert = document.querySelector("#work [role=alert]");
    if (alert) {
        alert.tabIndex = -1;
        alert.focus();
    }
});
document.body.addEventListener("htmx:sendError", () => {
    status.textContent = "Connection lost. Reconnect and reload before retrying.";
});
document.body.addEventListener("htmx:responseError", (event) => {
    if (event.detail.xhr.status === 401) location.assign("/picker");
    else status.textContent = "The request failed. Reload the picker screen before retrying.";
});
function connectionHint() {
    const indicator = element("picker-connection");
    if (!indicator) return;
    indicator.textContent = navigator.onLine ? "Online" : "Offline · saves on this device";
    indicator.dataset.offline = String(!navigator.onLine);
}
window.addEventListener("online", connectionHint);
window.addEventListener("offline", connectionHint);
connectionHint();
window.addEventListener("pagehide", stopCamera);
if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/picker/service-worker.js", { scope: "/picker" }).catch(() => {});
}
