"use strict";
(() => {
    const source = document.getElementById("updates");
    if (!source) return;
    const feedback = document.getElementById("feedback");
    const connection = document.getElementById("live-state");
    let chart, pending = false, retry = 1000, timer;
    let query = "", stateFilter = "", deadline = "";

    function filterOrders() {
        const form = document.getElementById("order-filters");
        if (!form) return;
        form.hidden = false;
        const rows = [...source.querySelectorAll("[data-order-ref]")];
        const needle = query.trim().toLowerCase();
        let shown = 0;
        for (const row of rows) {
            row.hidden = !row.dataset.orderRef.toLowerCase().includes(needle)
                || Boolean(stateFilter && stateFilter !== row.dataset.orderState)
                || Boolean(deadline && row.dataset.deadline !== deadline
                    && !(deadline === "risk" && row.dataset.deadline === "late"));
            if (!row.hidden) shown++;
        }
        const summary = document.getElementById("order-matches");
        form.querySelector("#export-orders").disabled = shown === 0;
        summary.hidden = false;
        summary.textContent = shown ? "Showing " + shown + " of " + rows.length + " orders." : "No orders match those filters.";
    }

    function restoreFilters() {
        const form = document.getElementById("order-filters");
        if (!form) return;
        form.elements.query.value = query;
        form.elements.status.value = stateFilter;
        form.elements.deadline.value = deadline;
        filterOrders();
    }

    source.addEventListener("input", (event) => {
        const form = event.target.closest("#order-filters");
        if (!form) return;
        query = form.elements.query.value;
        stateFilter = form.elements.status.value;
        deadline = form.elements.deadline.value;
        filterOrders();
    });
    source.addEventListener("submit", (event) => {
        if (event.target.id === "order-filters") event.preventDefault();
    });
    source.addEventListener("reset", (event) => {
        if (event.target.id !== "order-filters") return;
        query = stateFilter = deadline = "";
        setTimeout(restoreFilters);
    });

    source.addEventListener("click", (event) => {
        if (event.target.id !== "export-orders") return;
        const csv = [["Order", "Status", "Due", "Priority", "Deadline flag"]];
        for (const row of source.querySelectorAll("[data-order-ref]:not([hidden])")) {
            csv.push([row.dataset.orderRef, row.dataset.orderState,
                row.querySelector("time")?.dateTime || "", row.cells[3].textContent.trim(),
                row.dataset.deadline]);
        }
        // Keep externally supplied references as text when opened in spreadsheets.
        function escapeCell(value) {
            const safe = /^[\s\u0000-\u001f]*[=+@-]/.test(value) ? "'" + value : value;
            return '"' + safe.replaceAll('"', '""') + '"';
        }
        const content = csv.map(row => row.map(escapeCell).join(",")).join("\r\n");
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([content], {type: "text/csv;charset=utf-8"}));
        link.download = "pickplot-orders-" + new Date().toISOString().slice(0, 10) + ".csv";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    });

    function draw() {
        const canvas = document.getElementById("orders-chart");
        if (!canvas || !window.Chart) return;
        chart?.destroy();
        const counts = JSON.parse(canvas.dataset.orders);
        const states = ["queued", "in progress", "completed", "cancelled"];
        chart = new window.Chart(canvas, {
            type: "bar",
            data: {
                labels: ["Waiting", "Being picked", "Done", "Cancelled"],
                datasets: [{
                    data: states.map((state) => counts[state] || 0),
                    backgroundColor: ["#6454be", "#c26925", "#138169", "#9b6075"],
                    borderRadius: 5,
                }],
            },
            options: {
                responsive: true, maintainAspectRatio: false, animation: false,
                plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
            },
        });
    }

    function refresh(force = false) {
        if (!force && source.querySelector("form:not(#order-filters):focus-within")) {
            pending = true;
            return;
        }
        pending = false;
        if (window.htmx) window.htmx.trigger(document.getElementById("dashboard"), "refresh-dashboard");
        else if (force) location.reload();
    }

    function connect() {
        const url = new URL(source.dataset.live, location.origin);
        url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
        const socket = new WebSocket(url);
        socket.onmessage = () => {
            connection.textContent = "Live";
            retry = 1000;
            clearTimeout(timer);
            timer = setTimeout(refresh, 250);
        };
        socket.onclose = () => {
            connection.textContent = "Reconnecting";
            setTimeout(connect, retry);
            retry = Math.min(30_000, retry * 2);
        };
    }

    document.getElementById("refresh").onclick = () => refresh(true);
    source.addEventListener("focusout", () => { if (pending) setTimeout(refresh); });
    document.body.addEventListener("htmx:afterSwap", (event) => {
        if (event.detail.target.id === "dashboard") { draw(); restoreFilters(); }
    });
    document.body.addEventListener("htmx:afterRequest", (event) => {
        const xhr = event.detail.xhr;
        if (xhr.status === 401) location.assign("/supervisor");
        const message = xhr.getResponseHeader("X-PickPlot-Message");
        if (message) feedback.textContent = message;
        else if (!event.detail.successful) feedback.textContent = "The request did not complete. Review the form or refresh the dashboard.";
    });
    document.body.addEventListener("supervisor-change", () => refresh(true));
    setInterval(refresh, 30_000);
    draw();
    restoreFilters();
    connect();
})();
