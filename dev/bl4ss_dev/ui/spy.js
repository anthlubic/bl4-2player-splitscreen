"use strict";

// BL4SS page spy (dev only). Runs in every game page through the BL4 UI Link.
// 1. Records what the page asks the game (engine.call, with the answer), what it tells the game (engine.trigger)
//    and which game events it listens to (engine.on), and sends the lines to Python in batches.
// 2. A tiny REPL: Python's state holds {seq, view, js}; a page whose view matches runs js once per new seq and
//    sends back what it returned (or threw).

(function (ns) {
    var KEY = "bl4ss_spy";
    var FLUSH_MS = 300;
    var POLL_MS = 500;
    var MAX_ARG = 400;
    var view = ns.view || "";
    var pending = [];
    var lastSeq = -1;
    var stopped = false;
    var timers = [];

    function short(value) {
        var text;
        try {
            text = JSON.stringify(value);
        } catch (err) {
            text = String(value);
        }
        if (text === undefined) text = String(value);
        return text.length > MAX_ARG ? text.slice(0, MAX_ARG) + "..." : text;
    }

    function note(kind, name, args, extra) {
        if (stopped) return;
        var parts = [];
        for (var i = 0; i < args.length; i++) parts.push(short(args[i]));
        pending.push({ t: Date.now(), kind: kind, name: String(name), args: parts.join(", "), extra: extra || "" });
    }

    var eng = window.engine;
    var originals = {};
    if (eng && !eng.__bl4ssSpy) {
        eng.__bl4ssSpy = true;
        ["call", "trigger", "on"].forEach(function (method) {
            var original = eng[method];
            if (typeof original !== "function") return;
            originals[method] = original;
            eng[method] = function () {
                var args = Array.prototype.slice.call(arguments);
                var name = args[0];
                if (method === "on") {
                    note("on", name, []);
                    var handler = args[1];
                    if (typeof handler === "function") {
                        args[1] = function () {
                            note("event", name, Array.prototype.slice.call(arguments));
                            return handler.apply(this, arguments);
                        };
                    }
                    return original.apply(eng, args);
                }
                note(method, name, args.slice(1));
                var result = original.apply(eng, args);
                if (method === "call" && result && typeof result.then === "function") {
                    result.then(
                        function (value) { note("answer", name, [value]); },
                        function (err) { note("refused", name, [String(err)]); }
                    );
                }
                return result;
            };
        });
    }

    function flush() {
        if (pending.length) {
            var batch = pending;
            pending = [];
            ns.ext.send(KEY, { kind: "log", view: view, href: location.href, lines: batch });
        }
        if (!stopped) timers.push(setTimeout(flush, FLUSH_MS));
    }

    function poll() {
        ns.ext.get(KEY, false, function (snap) {
            var st = snap && snap.state;
            if (st && st.seq !== undefined && st.seq !== lastSeq) {
                var first = lastSeq === -1;
                lastSeq = st.seq;
                // A page that just started only takes requests made after it started
                if (!first && (st.view === "*" || st.view === view)) {
                    var out;
                    try {
                        out = short(new Function("ns", st.js)(ns));
                    } catch (err) {
                        out = "ERROR " + err + (err && err.stack ? "\n" + err.stack : "");
                    }
                    ns.ext.send(KEY, { kind: "result", view: view, seq: st.seq, out: out });
                }
            }
            if (!stopped) timers.push(setTimeout(poll, POLL_MS));
        });
    }

    ns.ext.teardowns[KEY] = function () {
        stopped = true;
        timers.forEach(clearTimeout);
        if (eng && eng.__bl4ssSpy) {
            for (var m in originals) eng[m] = originals[m];
            eng.__bl4ssSpy = false;
        }
    };

    note("loaded", view, [location.href]);
    flush();
    poll();
})(bl4linkNs);
