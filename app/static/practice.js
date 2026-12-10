"use strict";
const panels = [...document.querySelectorAll("[data-step]")];
const steps = [...document.querySelectorAll(".steps li")];
const pack = document.getElementById("pack");
const undo = document.getElementById("undo-pack");
const save = document.getElementById("save");
const quantity = document.getElementById("quantity-progress");
const feedback = document.getElementById("item-feedback");
const route = document.getElementById("walking-route");
const routeDot = document.getElementById("walking-dot");
const routeFeedback = document.getElementById("route-feedback");
let packed = 0;
let routeFrame;

function placeRouteDot(fraction, length) {
    const point = route.getPointAtLength(fraction * length);
    routeDot.setAttribute("cx", point.x);
    routeDot.setAttribute("cy", point.y);
}

document.getElementById("show-route").addEventListener("click", () => {
    cancelAnimationFrame(routeFrame);
    routeFeedback.textContent = "From the entrance, walk right and then turn left into the packing area.";
    const length = route.getTotalLength();
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
    placeRouteDot(reducedMotion ? 1 : 0, length);
    routeDot.removeAttribute("hidden");
    if (reducedMotion) return;

    const start = performance.now();
    const draw = (time) => {
        const progress = Math.max(0, Math.min((time - start) / 1800, 1));
        placeRouteDot(progress, length);
        if (progress < 1) routeFrame = requestAnimationFrame(draw);
    };
    routeFrame = requestAnimationFrame(draw);
});

function showStep(step) {
    cancelAnimationFrame(routeFrame);
    routeDot.setAttribute("hidden", "");
    routeFeedback.textContent = "";
    for (const [index, panel] of panels.entries()) panel.hidden = index !== step;
    for (const [index, label] of steps.entries()) {
        if (index === step) label.setAttribute("aria-current", "step");
        else label.removeAttribute("aria-current");
    }
    panels[step].querySelector("h2").focus();
}

for (const button of document.querySelectorAll("[data-next]")) {
    button.addEventListener("click", () => {
        const step = Number(button.dataset.next);
        if (step === 3 && packed !== 3) return;
        if (step === 0) {
            packed = 0;
            updatePacking();
            feedback.textContent = "";
        }
        showStep(step);
    });
}

document.querySelector("[data-wrong]").addEventListener("click", () => {
    feedback.textContent = "This order needs USB-C. Try that label.";
});

function updatePacking() {
    quantity.textContent = packed + " of 3 packed";
    pack.disabled = packed === 3;
    undo.disabled = packed === 0;
    save.disabled = packed !== 3;
}

pack.addEventListener("click", () => {
    packed += 1;
    updatePacking();
    if (!save.disabled) save.focus();
});

undo.addEventListener("click", () => {
    packed -= 1;
    updatePacking();
    if (undo.disabled) pack.focus();
});

if (location.pathname === "/static/practice.html" && location.protocol !== "file:") {
    document.querySelector("[data-app-link]").hidden = false;
}
