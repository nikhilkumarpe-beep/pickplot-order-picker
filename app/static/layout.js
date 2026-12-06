"use strict";
const field = (id) => document.getElementById(id);
const canvas = field("canvas");
const ctx = canvas.getContext("2d");
let token = "";
let revision = 0;
let graph;
let registered = [];
let selected;
let drag;
let busy = false;
let sequence = 0;

function setStatus(message) {
    field("status").textContent = message;
}

function errors(message) {
    if (Array.isArray(message)) {
        return message.map((error) => error.loc.join(".") + ": " + error.msg).join("; ");
    }
    return typeof message === "string" ? message : "The request failed.";
}

async function api(path, method = "GET", body) {
    const response = await fetch("/api/v1" + path, {
        method,
        headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(errors(result.detail));
    return result;
}

function action(handler) {
    return async (event) => {
        event.preventDefault();
        if (busy) return;
        busy = true;
        const controls = document.querySelectorAll("button, input, select");
        controls.forEach((control) => control.disabled = true);
        try {
            await handler();
        } catch (error) {
            setStatus(error.message);
        } finally {
            busy = false;
            controls.forEach((control) => control.disabled = false);
        }
    };
}

function path() {
    if (!field("warehouse").value) throw new Error("Select a warehouse.");
    return "/warehouses/" + field("warehouse").value + "/layout";
}

function options(id, entries, first) {
    const control = field(id);
    const previous = control.value;
    const items = entries.map(([value, name]) => new Option(name, value));
    control.replaceChildren(...(first ? [new Option(first, "")] : []), ...items);
    if (items.some((option) => option.value === previous)) control.value = previous;
}

function paintReport(report) {
    const entries = [
        ...report.errors,
        ...report.dead_ends.map((id) => "Dead end: " + id),
        ...report.blocked_edges.map((edge) => "Blocked connection: " + edge),
    ];
    if (!entries.length) entries.push("No layout issues found.");
    field("report").replaceChildren(...entries.map((message) => {
        const item = document.createElement("li");
        item.textContent = message;
        return item;
    }));
}

function blank() {
    return { grid: 20, entry: "", nodes: [], edges: [], areas: [] };
}

function sync() {
    const entries = graph.nodes.map((node) => [node.id, node.id + " · floor " + node.floor]);
    options("source", entries, "Select point");
    options("target", entries, "Select point");
    const placed = new Set(graph.nodes.map((node) => node.location_code));
    options("location", registered.filter((code) => !placed.has(code)).map((code) => [code, code]), "Aisle point only");
    options("connections", graph.edges.map((edge, index) => [
        String(index), edge.source + (edge.bidirectional ? " ↔ " : " → ") + edge.target,
    ]), "Select connection");
    field("selection").textContent = selected ? "Selected " + selected.item.id : "Nothing selected.";
    draw();
}

function modified() {
    field("report").replaceChildren();
    sync();
}

function draw() {
    if (!graph) return;
    const floor = Number(field("floor").value);
    const zoom = Number(field("zoom").value);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.save();
    ctx.scale(zoom, zoom);
    const width = canvas.width / zoom, height = canvas.height / zoom;
    const spacing = graph.grid * Math.max(1, Math.ceil(12 / (graph.grid * zoom)));
    ctx.lineWidth = 1 / zoom;
    ctx.strokeStyle = "#dbe7dc";
    ctx.beginPath();
    for (let x = 0; x <= width; x += spacing) { ctx.moveTo(x, 0); ctx.lineTo(x, height); }
    for (let y = 0; y <= height; y += spacing) { ctx.moveTo(0, y); ctx.lineTo(width, y); }
    ctx.stroke();
    ctx.font = (13 / zoom) + "px system-ui";
    for (const area of graph.areas.filter((area) => area.floor === floor)) {
        ctx.fillStyle = { zone: "#d8eedb", rack: "#b2cad8", blocked: "#ffb9a6" }[area.kind];
        ctx.fillRect(area.x, area.y, area.width, area.height);
        ctx.strokeStyle = selected?.item === area ? "#ce5b20" : "#52776b";
        ctx.strokeRect(area.x, area.y, area.width, area.height);
        ctx.fillStyle = "#17342e";
        ctx.fillText(area.label, area.x + 4 / zoom, area.y + 15 / zoom);
    }
    const nodes = new Map(graph.nodes.map((node) => [node.id, node]));
    for (const edge of graph.edges) {
        const a = nodes.get(edge.source), b = nodes.get(edge.target);
        if (!a || !b) continue;
        if (a.floor !== b.floor) {
            const endpoint = a.floor === floor ? a : b.floor === floor ? b : null;
            if (endpoint) {
                const other = endpoint === a ? b : a;
                ctx.fillStyle = "#4c2b81";
                ctx.fillText(edge.kind + " · " + other.floor, endpoint.x + 9 / zoom, endpoint.y + 20 / zoom);
            }
            continue;
        }
        if (a.floor !== floor) continue;
        ctx.strokeStyle = "#235f73";
        ctx.lineWidth = 3 / zoom;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        if (!edge.bidirectional) {
            const heading = Math.atan2(b.y - a.y, b.x - a.x);
            const x = (a.x + b.x) / 2, y = (a.y + b.y) / 2, size = 10 / zoom;
            ctx.beginPath();
            ctx.moveTo(x - size * Math.cos(heading - 0.55), y - size * Math.sin(heading - 0.55));
            ctx.lineTo(x, y);
            ctx.lineTo(x - size * Math.cos(heading + 0.55), y - size * Math.sin(heading + 0.55));
            ctx.stroke();
        }
    }
    for (const node of graph.nodes.filter((node) => node.floor === floor)) {
        ctx.fillStyle = selected?.item === node ? "#ce5b20" : node.id === graph.entry ? "#1c763f" : "#235f73";
        ctx.beginPath();
        ctx.arc(node.x, node.y, 6 / zoom, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#17342e";
        ctx.fillText(node.location_code || node.id, node.x + 9 / zoom, node.y - 4 / zoom);
    }
    ctx.restore();
}

function point(event) {
    const rect = canvas.getBoundingClientRect();
    const zoom = Number(field("zoom").value);
    return {
        x: (event.clientX - rect.left) * canvas.width / rect.width / zoom,
        y: (event.clientY - rect.top) * canvas.height / rect.height / zoom,
    };
}

function snap(value) {
    return Math.max(0, Math.min(graph.grid * Math.floor(10000 / graph.grid),
        Math.round(value / graph.grid) * graph.grid));
}

function nextId(prefix) {
    let id;
    do { id = prefix + (++sequence); }
    while ([...graph.nodes, ...graph.areas].some((item) => item.id === id));
    return id;
}

canvas.addEventListener("pointerdown", (event) => {
    if (busy || !graph) return;
    const p = point(event), floor = Number(field("floor").value), tool = field("tool").value;
    if (!field("floor").checkValidity()) return;
    if (tool === "move") {
        const node = [...graph.nodes].reverse().find((n) => n.floor === floor &&
            Math.hypot(n.x - p.x, n.y - p.y) < 12 / Number(field("zoom").value));
        const area = [...graph.areas].reverse().find((a) => a.floor === floor &&
            a.x <= p.x && a.x + a.width >= p.x && a.y <= p.y && a.y + a.height >= p.y);
        const item = node || area;
        selected = item ? { type: node ? "node" : "area", item } : null;
        if (item) {
            drag = { item, x: p.x - item.x, y: p.y - item.y };
            canvas.setPointerCapture(event.pointerId);
        }
    } else if (tool === "node") {
        const item = { id: nextId("P"), x: snap(p.x), y: snap(p.y), floor,
            location_code: field("location").value || null };
        graph.nodes.push(item);
        graph.entry ||= item.id;
        selected = { type: "node", item };
    } else {
        const item = { id: nextId("A"), kind: tool, label: field("label").value.trim() || tool,
            x: snap(p.x), y: snap(p.y), floor, width: graph.grid * 4, height: graph.grid * 2 };
        graph.areas.push(item);
        selected = { type: "area", item };
    }
    modified();
});
canvas.addEventListener("pointermove", (event) => {
    if (!drag || busy) return;
    const p = point(event);
    drag.item.x = snap(p.x - drag.x);
    drag.item.y = snap(p.y - drag.y);
    draw();
});
canvas.addEventListener("lostpointercapture", () => { drag = null; });

field("remove").onclick = () => {
    if (!selected) return;
    const id = selected.item.id;
    if (selected.type === "node") {
        graph.nodes = graph.nodes.filter((node) => node.id !== id);
        graph.edges = graph.edges.filter((edge) => edge.source !== id && edge.target !== id);
        if (graph.entry === id) graph.entry = graph.nodes[0]?.id || "";
    } else {
        graph.areas = graph.areas.filter((area) => area.id !== id);
    }
    selected = null;
    modified();
};
field("entry").onclick = () => {
    if (selected?.type === "node") {
        graph.entry = selected.item.id;
        modified();
    }
};
field("grid").onchange = () => {
    if (field("grid").checkValidity()) graph.grid = Number(field("grid").value);
    else field("grid").value = graph.grid;
    modified();
};
field("floor").onchange = draw;
field("zoom").oninput = draw;

field("connect").onclick = () => {
    const source = field("source").value, target = field("target").value;
    if (!source || !target || source === target || !field("cost").checkValidity() || !Number(field("cost").value)) {
        setStatus("Select two distinct points and enter a valid cost.");
        return;
    }
    graph.edges.push({ source, target, kind: field("kind").value, cost: Number(field("cost").value),
        bidirectional: field("two-way").checked });
    modified();
};
field("remove-edge").onclick = () => {
    if (field("connections").value !== "") graph.edges.splice(Number(field("connections").value), 1);
    modified();
};

async function load() {
    const data = await api(path());
    revision = data.revision;
    graph = data.graph || blank();
    registered = data.registered_locations;
    selected = null;
    field("pattern").value = data.pattern;
    field("grid").value = graph.grid;
    field("floor").value = graph.nodes[0]?.floor ?? 0;
    modified();
    setStatus("Loaded layout revision " + revision + ".");
}

field("login").onsubmit = action(async () => {
    token = "";
    field("studio").hidden = true;
    const password = field("password").value;
    field("password").value = "";
    const auth = await api("/auth/token", "POST", { tenant: field("tenant").value,
        email: field("email").value, password });
    token = auth.access_token;
    const warehouses = await api("/warehouses");
    options("warehouse", warehouses.map((row) => [row.id, row.name]));
    await load();
    field("studio").hidden = false;
});
field("reload").onclick = action(load);
field("warehouse").onchange = action(async () => {
    graph = blank();
    registered = [];
    revision = -1;
    selected = null;
    modified();
    await load();
});
field("validate").onclick = action(async () => {
    const report = await api(path() + "/validate", "POST", { graph, pattern: field("pattern").value });
    paintReport(report);
    setStatus(report.errors.length ? "Resolve validation errors before saving." : "Layout can be saved.");
});
field("save").onclick = action(async () => {
    const payload = { graph, pattern: field("pattern").value };
    const report = await api(path() + "/validate", "POST", payload);
    paintReport(report);
    if (report.errors.length) throw new Error("Resolve validation errors before saving.");
    const data = await api(path(), "PUT", { ...payload, revision });
    revision = data.revision;
    registered = data.registered_locations;
    setStatus("Saved layout revision " + revision + ".");
});
field("import").onclick = action(async () => {
    const file = field("file").files[0];
    const format = file?.name.split(".").pop().toLowerCase();
    if (!file || !["csv", "json"].includes(format) || file.size > 1_000_000) {
        throw new Error("Choose a CSV or JSON file up to 1 MB.");
    }
    const data = await api(path() + "/import", "POST", { format, content: await file.text() });
    graph = data.graph;
    selected = null;
    field("grid").value = graph.grid;
    field("floor").value = graph.nodes[0].floor;
    sync();
    paintReport(data.report);
    setStatus("Imported a draft. Save to apply it to the warehouse.");
});
for (const button of document.querySelectorAll("[data-token]")) {
    button.onclick = () => { field("pattern").value += button.dataset.token; };
}
field("preview").onclick = action(async () => {
    field("code").textContent = "";
    const values = Object.fromEntries(["zone", "aisle", "bay", "level"].map((key) => [
        key, field("example-" + key).value,
    ]));
    const output = await api("/layout-pattern/preview", "POST", { ...values, pattern: field("pattern").value });
    field("code").textContent = output.code;
});
