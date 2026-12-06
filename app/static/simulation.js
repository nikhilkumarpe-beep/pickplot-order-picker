"use strict";
(() => {
    let charts = [];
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
                        backgroundColor: ["#187656", "#b66015", "#5871a6", "#774785", "#647977"],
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
