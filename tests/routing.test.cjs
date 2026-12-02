const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const test = require('node:test');

function registerTests(test, assert, source) {
    function loadApp({ reducedMotion = false } = {}) {
        const nodes = new Map();
        const timers = new Map();
        let timerId = 0;

        function createNode() {
            const classes = new Set();
            const listeners = {};
            return {
                value: '', style: {}, innerHTML: '', textContent: '',
                classList: {
                    add: name => classes.add(name),
                    remove: name => classes.delete(name),
                    contains: name => classes.has(name),
                },
                appendChild: child => nodes.set(child.id, child),
                addEventListener: (name, handler) => { listeners[name] = handler; },
                emit: name => listeners[name](),
            };
        }

        const document = {
            getElementById(id) {
                if (!nodes.has(id)) nodes.set(id, createNode());
                return nodes.get(id);
            },
            createElement: createNode,
        };
        const schedule = callback => {
            timerId += 1;
            timers.set(timerId, callback);
            return timerId;
        };
        const getApi = new Function('document', 'setTimeout', 'clearTimeout', 'performance', 'window',
            source + '\nreturn { parseScenario, findOptimalRoute };');
        const window = { matchMedia: () => ({ matches: reducedMotion }) };
        const api = getApi(document, schedule, id => timers.delete(id), { now: () => 0 }, window);
        return { ...api, node: document.getElementById, timers };
    }

    test('BFS finds the shortest route around an obstacle', () => {
        const { findOptimalRoute } = loadApp();
        const result = findOptimalRoute([[0, 1, 0], [0, 0, 0]], [0, 0], [0, 2]);
        assert.deepEqual(result.path, [[0, 0], [1, 0], [1, 1], [1, 2], [0, 2]]);
        assert.equal(result.total_steps, 4);
        assert.equal(result.target_reached, true);
    });

    test('BFS reports an unreachable target and handles identical endpoints', () => {
        const { findOptimalRoute } = loadApp();
        assert.equal(findOptimalRoute([[0, 1, 0]], [0, 0], [0, 2]).target_reached, false);
        assert.equal(findOptimalRoute([[0]], [0, 0], [0, 0]).total_steps, 0);
    });

    test('scenario parsing rejects malformed grids and coordinates', () => {
        const { parseScenario } = loadApp();
        assert.throws(() => parseScenario('null'), /object/);
        assert.throws(() => parseScenario('{"grid":[[0],[]]}'), /equal-length/);
        assert.throws(() => parseScenario('{"grid":[[0]],"start":[0.5,0],"target":[0,0]}'), /two integers/);
        assert.throws(() => parseScenario('{"grid":[[0,1]],"start":[0,0],"target":[0,1]}'), /walkable/);
    });

    test('scenario parsing accepts the legacy targets array', () => {
        const { parseScenario } = loadApp();
        const data = parseScenario('{"grid":[[0,0]],"start":[0,0],"targets":[[0,1]]}');
        assert.deepEqual(data.target, [0, 1]);
    });

    test('route control renders output and clearing cancels pending animation', () => {
        const { node, timers } = loadApp();
        node('json-input').value = '{"grid":[[0,0,0]],"start":[0,0],"target":[0,2]}';
        node('btn-find-route').emit('click');
        assert.equal(JSON.parse(node('json-output').value).total_steps, 2);
        assert.equal(timers.size, 1);
        node('btn-clear-grid').emit('click');
        assert.equal(timers.size, 0);
        assert.equal(node('json-output').value, '');
    });

    test('long routes highlight every intermediate cell immediately', () => {
        const { node, timers } = loadApp();
        node('json-input').value = JSON.stringify({
            grid: [Array(80).fill(0)], start: [0, 0], target: [0, 79]
        });
        node('btn-find-route').emit('click');
        assert.equal(timers.size, 0);
        for (let column = 1; column < 79; column += 1) {
            assert.equal(node(`cell-0-${column}`).className, 'grid-cell path path-static');
        }
        assert.ok(node('cell-0-0').classList.contains('start'));
        assert.ok(node('cell-0-79').classList.contains('target'));
    });

    test('reduced motion highlights short routes immediately', () => {
        const { node, timers } = loadApp({ reducedMotion: true });
        node('json-input').value = '{"grid":[[0,0,0]],"start":[0,0],"target":[0,2]}';
        node('btn-find-route').emit('click');
        assert.equal(timers.size, 0);
        assert.equal(node('cell-0-1').className, 'grid-cell path path-static');
    });
}

registerTests(test, assert, readFileSync(join(__dirname, '../script.js'), 'utf8'));
