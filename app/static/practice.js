"use strict";
const panels = [...document.querySelectorAll("[data-step]")];
const steps = [...document.querySelectorAll(".steps li")];
const pack = document.getElementById("pack");
const save = document.getElementById("save");
const quantity = document.getElementById("quantity-progress");
const feedback = document.getElementById("item-feedback");
let packed = 0;

function showStep(step) {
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
            pack.disabled = false;
            save.disabled = true;
            quantity.textContent = "0 of 3 packed";
            feedback.textContent = "";
        }
        showStep(step);
    });
}

document.querySelector("[data-wrong]").addEventListener("click", () => {
    feedback.textContent = "This order needs USB-C. Try that label.";
});

pack.addEventListener("click", () => {
    packed += 1;
    quantity.textContent = packed + " of 3 packed";
    if (packed === 3) {
        pack.disabled = true;
        save.disabled = false;
        save.focus();
    }
});

if (location.pathname === "/static/practice.html" && location.protocol !== "file:") {
    document.querySelector("[data-app-link]").hidden = false;
}
