"use strict";
(() => {
    let charts = [];
    const match = document.getElementById("match-team");
    if (match) {
        match.hidden = false;
        match.onclick = () => {
            const first = document.querySelector("input[name='pickers_a']");
            const second = document.querySelector("input[name='pickers_b']");
            if (first.reportValidity()) {
                second.value = first.value;
                second.focus();
            }
        };
    }
    function draw() {
        charts.forEach((chart) => chart.destroy());
        charts = [];
        const board = document.querySelector("[data-compare]");
        if (!board || !window.Chart) return;
        const results = JSON.parse(board.dataset.compare);
        for (const canvas of board.querySelectorAll("canvas")) {
            charts.push(new window.Chart(canvas, {
                type: "bar",
                data: {
                    labels: results.map((row) => row.label + " · " + row.strategy),
                    datasets: [{
                        data: results.map((row) => row[canvas.dataset.metric]),
                        backgroundColor: ["#6449bc", "#15927a", "#b66015", "#774785", "#647977"],
                    }],
                },
                options: {
                    responsive: true, maintainAspectRatio: false,
                    plugins: { legend: { display: false } },
                    scales: { y: { beginAtZero: true } },
                },
            }));
        }
    }
    document.body.addEventListener("htmx:afterSwap", (event) => {
        if (event.detail.target.id === "simulation-result") draw();
    });
    draw();
})();
