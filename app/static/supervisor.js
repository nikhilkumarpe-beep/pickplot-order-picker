"use strict";
(() => {
    const source = document.getElementById("updates");
    if (!source) return;
    const feedback = document.getElementById("feedback");
    const connection = document.getElementById("live-state");
    let chart, pending = false, retry = 1000, timer;

    function draw() {
        const canvas = document.getElementById("orders-chart");
        if (!canvas || !window.Chart) return;
        chart?.destroy();
        const counts = JSON.parse(canvas.dataset.orders);
        const states = ["queued", "in progress", "completed", "cancelled"];
        chart = new window.Chart(canvas, {
            type: "bar",
            data: {
                labels: states,
                datasets: [{
                    data: states.map((state) => counts[state] || 0),
                    backgroundColor: ["#647977", "#b66015", "#187656", "#975047"],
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
        if (!force && source.querySelector("form:focus-within")) {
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
            connection.textContent = "Polling · reconnecting";
            setTimeout(connect, retry);
            retry = Math.min(30_000, retry * 2);
        };
    }

    document.getElementById("refresh").onclick = () => refresh(true);
    source.addEventListener("focusout", () => { if (pending) setTimeout(refresh); });
    document.body.addEventListener("htmx:afterSwap", (event) => {
        if (event.detail.target.id === "dashboard") draw();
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
    connect();
})();
