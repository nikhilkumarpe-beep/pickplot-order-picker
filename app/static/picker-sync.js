"use strict";
(() => {
    if (!window.indexedDB || !window.crypto?.randomUUID) return;
    const id = (key) => document.getElementById(key);
    const panel = id("sync-panel");
    const owner = panel?.dataset.owner;
    const status = (text) => { id("sync-status").textContent = text; };
    let snapshot, offlinePick, socket, sending = false, refreshing = false, storageReady = false;
    let retry = 1000, refreshAgain = false, liveUpdatePending = false, capturing = false;
    let editVersion = 0;

    const opened = new Promise((resolve, reject) => {
        const request = indexedDB.open("pickplot-picker", 1);
        request.onupgradeneeded = () => {
            request.result.createObjectStore("state");
            request.result.createObjectStore("events", { keyPath: "event_id" });
        };
        request.onerror = () => reject(request.error);
        request.onsuccess = () => { storageReady = true; resolve(request.result); };
    });

    async function store(name, mode, operation) {
        const database = await opened;
        return new Promise((resolve, reject) => {
            const transaction = database.transaction(name, mode);
            const request = operation(transaction.objectStore(name));
            transaction.oncomplete = () => resolve(request.result);
            transaction.onabort = () => reject(transaction.error || request.error);
            transaction.onerror = () => reject(transaction.error || request.error);
        });
    }

    const state = (operation) => store("state", "readwrite", operation);
    const events = (operation) => store("events", "readwrite", operation);
    const reportError = () => status("Local storage is unavailable. Keep this screen open and try again.");

    async function remember() {
        const work = id("work"), form = id("record-pick");
        snapshot = form && work?.dataset.warehouse ? {
            owner, warehouse: work.dataset.warehouse, drafts: JSON.parse(work.dataset.drafts), expires: Date.now() + 8 * 60 * 60 * 1000,
        } : null;
        if (snapshot) await state((rows) => rows.put(snapshot, "active"));
        else await state((rows) => rows.delete("active"));
    }

    async function queueView() {
        const active = owner || snapshot?.owner;
        const rows = (await events((data) => data.getAll())).filter((event) => event.owner === active);
        id("sync-conflicts").replaceChildren(...rows.filter((event) => event.conflict).map((event) => {
            const item = document.createElement("li"), dismiss = document.createElement("button");
            item.textContent = event.conflict + " ";
            dismiss.textContent = "Dismiss";
            dismiss.onclick = async () => {
                try { await events((data) => data.delete(event.event_id)); await queueView(); }
                catch { reportError(); }
            };
            item.append(dismiss);
            return item;
        }));
        const pending = rows.filter((event) => !event.conflict);
        if (pending.length) status(pending.length + " scan(s) queued.");
        return pending.sort((a, b) => a.created - b.created);
    }

    async function offlineNext() {
        const queued = await queueView();
        offlinePick = snapshot.drafts?.find((item) => !queued.some((event) => event.task_id === item.task));
        const form = id("record-pick"), mode = id("offline-mode");
        form.hidden = !offlinePick;
        if (!offlinePick) return;
        id("offline-pick").textContent = offlinePick.quantity + " × " + offlinePick.item + " at " + offlinePick.location + (offlinePick.tote ? " · Tote " + offlinePick.tote : "");
        id("offline-lot").required = Boolean(offlinePick.lot);
        id("offline-count-label").hidden = !offlinePick.require_count;
        id("offline-count").required = offlinePick.require_count;
        if (offlinePick.lot) id("offline-pick").textContent += " · Lot " + offlinePick.lot;
        mode.querySelector('option[value="substitute"]')?.remove();
        if (offlinePick.options.length) mode.add(new Option("Use an approved replacement", "substitute"));
    }

    function hasPickEntry() {
        const form = id("record-pick");
        if (!form) return false;
        return [...form.querySelectorAll("input:not([type=hidden]), select")]
            .some((input) => input.matches("select") ? input.selectedIndex > 0 : input.value || input.validity.badInput);
    }

    async function refresh() {
        if (!owner || !navigator.onLine || hasPickEntry()) return;
        if (refreshing) { refreshAgain = true; return; }
        refreshing = true;
        const requestedAt = editVersion;
        const work = id("work"), url = new URL("/picker", location.origin);
        if (work?.dataset.warehouse) url.searchParams.set("warehouse", work.dataset.warehouse);
        try {
            const response = await fetch(url, { headers: { "HX-Request": "true" }, cache: "no-store" });
            if (response.status === 401) { location.assign(url); return; }
            if (!response.ok) throw Error("Assignment refresh failed.");
            const markup = await response.text();
            if (id("work") !== work || editVersion !== requestedAt) return;
            if (window.htmx) window.htmx.swap(work, markup, { swapStyle: "outerHTML" });
            else {
                const replacement = new DOMParser().parseFromString(markup, "text/html").getElementById("work");
                if (!replacement) throw Error("Missing assignment.");
                work.replaceWith(replacement);
                await remember();
            }
        } finally {
            refreshing = false;
            if (refreshAgain) { refreshAgain = false; await refresh(); }
        }
    }

    async function drain() {
        if (!owner || sending || !navigator.onLine) return;
        sending = true;
        let changed = false;
        try {
            for (const queued of await queueView()) {
                const { event_id, warehouse_id, task_id, scan } = queued;
                const response = await fetch("/picker/sync", {
                    method: "POST", headers: { "Content-Type": "application/json", "X-Picker-CSRF": panel.dataset.csrf },
                    body: JSON.stringify({ event_id, warehouse_id, task_id, scan }),
                });
                if (response.status === 401 || response.status === 403) {
                    status("Sign in again to send your saved scans.");
                    break;
                }
                if (!response.ok && ![409, 422].includes(response.status)) throw Error("Sync paused.");
                const result = await response.json();
                if (response.ok && result.status === "applied") {
                    await events((rows) => rows.delete(event_id));
                    status(result.detail);
                } else {
                    const conflict = typeof result.detail === "string" ? result.detail : "Invalid scan data.";
                    await events((rows) => rows.put({ ...queued, conflict }));
                    status("Server rejected a scan. Review the reason below and reload the assignment.");
                }
                changed = true;
            }
            await queueView();
            if (changed) await refresh();
        } catch {
            status("Your scans are still on this device. Try sending them again.");
        } finally {
            sending = false;
            if (liveUpdatePending) {
                liveUpdatePending = false;
                updateWork();
            }
        }
    }

    function matchesPending(row, candidate) {
        return !row.conflict && row.owner === candidate.owner
            && row.warehouse_id === candidate.warehouse_id && row.task_id === candidate.task_id;
    }

    async function enqueue(candidate) {
        // Keep the check and insert in one transaction so other tabs see the same queue.
        const rows = await events((data) => {
            const read = data.getAll();
            read.addEventListener("success", () => {
                if (!read.result.some((row) => matchesPending(row, candidate))) data.add(candidate);
            });
            return read;
        });
        return !rows.some((row) => matchesPending(row, candidate));
    }

    async function capture(form) {
        const data = new FormData(form);
        if (owner) await remember();
        if (!snapshot || snapshot.expires < Date.now()) {
            status("The saved assignment expired. Reconnect before recording a pick.");
            return;
        }
        const stored = snapshot, draft = owner
            ? stored.drafts.find((item) => item.task === form.dataset.task) : offlinePick;
        if (!draft) return;
        const scan = Object.fromEntries(["location", "item", "mode", "reason"].map((key) => [key, data.get(key)]));
        scan.quantity = Number(data.get("quantity"));
        if (data.get("lot")) scan.lot = data.get("lot");
        if (data.get("counted")) scan.counted = Number(data.get("counted"));
        const queued = await enqueue({
            owner: stored.owner, event_id: crypto.randomUUID(), warehouse_id: stored.warehouse,
            task_id: draft.task, scan, created: Date.now(),
        });
        if (!queued) {
            status("This pick is already queued. Wait for server confirmation.");
            return;
        }
        form.reset();
        if (owner) {
            await queueView();
            if (navigator.onLine) await drain();
            else location.assign("/picker");
        } else await offlineNext();
    }

    document.addEventListener("submit", (event) => {
        const form = event.target;
        if (form.id === "record-pick" && storageReady) {
            event.preventDefault();
            event.stopImmediatePropagation();
            if (capturing) return;
            capturing = true;
            const button = form.querySelector("button[type=submit]");
            if (button) button.disabled = true;
            void capture(form).catch(reportError).finally(() => {
                capturing = false;
                if (button) button.disabled = false;
            });
        } else if (form.id === "picker-logout" && storageReady) {
            event.preventDefault();
            void state((rows) => rows.delete("active")).then(() => form.submit()).catch(reportError);
        }
    }, true);

    function notePickEdit(event) {
        if (event.target.form?.id === "record-pick") editVersion++;
    }

    function updateWork() {
        if (sending) liveUpdatePending = true;
        else if (hasPickEntry()) status("This pick changed. Finish your entry or reload to see the update.");
        else void refresh().catch(reportError);
    }

    function connect() {
        if (!owner || !navigator.onLine) return;
        const scheme = location.protocol === "https:" ? "wss:" : "ws:";
        if (socket && socket.readyState < WebSocket.CLOSING) return;
        socket = new WebSocket(scheme + "//" + location.host + "/picker/events");
        socket.onmessage = ({ data }) => {
            const { type } = JSON.parse(data);
            if (type === "picking.changed" || type === "ready") updateWork();
            retry = 1000;
        };
        socket.onclose = ({ code }) => {
            if (code === 1008) return;
            setTimeout(connect, retry);
            retry = Math.min(retry * 2, 30_000);
        };
    }

    if (owner) {
        document.addEventListener("focusin", notePickEdit);
        document.addEventListener("input", notePickEdit);
        document.addEventListener("change", notePickEdit);
        id("sync-now").onclick = drain;
        document.body.addEventListener("htmx:afterSwap", () => { void remember().catch(reportError); });
        window.addEventListener("online", () => { void drain(); connect(); });
        void remember().then(drain).catch(reportError);
        connect();
    } else if (id("offline-pick")) {
        window.addEventListener("online", () => {
            const url = new URL("/picker", location.origin);
            if (snapshot?.warehouse) url.searchParams.set("warehouse", snapshot.warehouse);
            location.assign(url);
        });
        void state((rows) => rows.get("active")).then(async (saved) => {
            snapshot = saved;
            if (!saved || saved.expires < Date.now()) {
                status("There is no recent offline assignment on this device.");
                return;
            }
            await offlineNext();
        }).catch(reportError);
    }
})();
