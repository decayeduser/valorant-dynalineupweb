// Shared API client, sanitization, YouTube clip helpers, and badge formatters for ValoLineup AI.

(function () {
    const DEFAULT_API_BASE = "https://dull-1.tailed6f04.ts.net:8443";

    const urlApi = new URLSearchParams(window.location.search).get("api");
    if (urlApi && /^https?:\/\//i.test(urlApi)) {
        localStorage.setItem("valo_api_base", urlApi.replace(/\/+$/, ""));
    }

    window.getApiBase = function () {
        const stored = (localStorage.getItem("valo_api_base") || "").trim();
        return (stored || DEFAULT_API_BASE).replace(/\/+$/, "");
    };

    window.setApiBase = function (url) {
        const clean = (url || "").trim().replace(/\/+$/, "");
        if (clean) localStorage.setItem("valo_api_base", clean);
        else localStorage.removeItem("valo_api_base");
    };

    window.getAdminToken = function () {
        return (localStorage.getItem("valo_admin_token") || "").trim();
    };

    window.setAdminToken = function (tok) {
        const clean = (tok || "").trim();
        if (clean) localStorage.setItem("valo_admin_token", clean);
        else localStorage.removeItem("valo_admin_token");
    };

    window.escHtml = function (val) {
        return String(val ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    };

    window.resolveFrameUrl = function (path) {
        if (!path) return null;
        if (/^https?:\/\//i.test(path)) return path;
        return `${window.getApiBase()}${path.startsWith("/") ? "" : "/"}${path}`;
    };

    window.apiFetch = async function (path, options = {}) {
        const base = window.getApiBase();
        const headers = Object.assign({}, options.headers || {});
        if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
            headers["Content-Type"] = "application/json";
            options = Object.assign({}, options, { body: JSON.stringify(options.body) });
        }
        const tok = window.getAdminToken();
        if (options.auth && tok) {
            headers["X-Admin-Token"] = tok;
        }
        const resp = await fetch(`${base}${path}`, Object.assign({}, options, { headers }));
        const text = await resp.text();
        let data = null;
        try {
            data = text ? JSON.parse(text) : null;
        } catch {
            data = { detail: text };
        }
        if (!resp.ok) {
            const msg = (data && (data.detail || data.message)) || `HTTP ${resp.status}`;
            const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
            err.status = resp.status;
            throw err;
        }
        return data;
    };

    function normalizeLineup(raw) {
        const frames = raw.frames || {};
        return Object.assign({}, raw, {
            map: String(raw.map || "").toLowerCase(),
            agent: String(raw.agent || "sova").toLowerCase(),
            ability: String(raw.ability || "recon_bolt").toLowerCase(),
            side: String(raw.side || "attack").toLowerCase(),
            image: raw.image || `map_backgrounds/${String(raw.map || "ascent").toLowerCase()}.jpg`,
            target: Array.isArray(raw.target) ? [Number(raw.target[0]), Number(raw.target[1])] : [50, 50],
            origin: Array.isArray(raw.origin) ? [Number(raw.origin[0]), Number(raw.origin[1])] : [50, 60],
            clip_start_sec: Number(raw.clip_start_sec || 0),
            clip_end_sec: raw.clip_end_sec != null ? Number(raw.clip_end_sec) : null,
            frames: {
                stand: window.resolveFrameUrl(frames.stand),
                aim: window.resolveFrameUrl(frames.aim),
                land: window.resolveFrameUrl(frames.land),
            },
        });
    }

    /** Loads live lineups from the Pi 5 SQLite API, seamlessly falling back to static lineups.js. */
    window.loadAllLineups = async function (params = {}) {
        const staticList = Array.isArray(window.lineupsData)
            ? window.lineupsData.map(normalizeLineup)
            : [];
        const qs = new URLSearchParams();
        if (params.map) qs.set("map", params.map);
        if (params.agent) qs.set("agent", params.agent);
        if (params.ability) qs.set("ability", params.ability);
        if (params.side) qs.set("side", params.side);
        if (params.status) qs.set("status", params.status);
        qs.set("limit", String(params.limit || 1000));

        try {
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 7000);
            const data = await window.apiFetch(`/api/lineups?${qs.toString()}`, {
                signal: controller.signal,
            });
            clearTimeout(timer);
            const live = Array.isArray(data.lineups) ? data.lineups.map(normalizeLineup) : [];
            const seen = new Set(live.map((x) => x.id));
            const merged = live.concat(staticList.filter((x) => !seen.has(x.id)));
            window.liveApiOnline = true;
            return { lineups: merged, online: true, liveCount: live.length };
        } catch (err) {
            console.warn("Live API unreachable, using static lineups.js fallback:", err.message);
            window.liveApiOnline = false;
            return { lineups: staticList, online: false, liveCount: 0, error: err.message };
        }
    };

    window.extractYouTubeId = function (url) {
        if (!url) return "";
        const s = String(url).trim();
        const patterns = [
            /[?&]v=([A-Za-z0-9_-]{11})/,
            /youtu\.be\/([A-Za-z0-9_-]{11})/,
            /youtube\.com\/shorts\/([A-Za-z0-9_-]{11})/,
            /youtube\.com\/embed\/([A-Za-z0-9_-]{11})/,
        ];
        for (const p of patterns) {
            const m = s.match(p);
            if (m) return m[1];
        }
        return "";
    };

    window.buildYouTubeEmbed = function (url, startSec, endSec) {
        const vid = window.extractYouTubeId(url);
        if (!vid) return url || "";
        const qs = new URLSearchParams();
        qs.set("rel", "0");
        qs.set("modestbranding", "1");
        const start = Math.max(0, Math.floor(Number(startSec || 0)));
        if (start > 0) qs.set("start", String(start));
        const end = endSec != null ? Math.ceil(Number(endSec)) : 0;
        if (end > start + 2) qs.set("end", String(end));
        return `https://www.youtube.com/embed/${vid}?${qs.toString()}`;
    };

    window.buildYouTubeWatchUrl = function (url, startSec) {
        const vid = window.extractYouTubeId(url);
        if (!vid) return url || "#";
        const start = Math.max(0, Math.floor(Number(startSec || 0)));
        return start > 0
            ? `https://www.youtube.com/watch?v=${vid}&t=${start}s`
            : `https://www.youtube.com/watch?v=${vid}`;
    };

    window.formatSec = function (sec) {
        const s = Math.max(0, Math.floor(Number(sec || 0)));
        const m = Math.floor(s / 60);
        const r = s % 60;
        return `${m}:${r < 10 ? "0" : ""}${r}`;
    };

    const ABILITY_META = {
        recon_bolt: { label: "Recon Bolt", cls: "badge-recon" },
        shock_dart: { label: "Shock Dart", cls: "badge-shock" },
        double_shock: { label: "Double Shock", cls: "badge-shock" },
        incendiary: { label: "Incendiary", cls: "badge-molly" },
        snake_bite: { label: "Snake Bite", cls: "badge-poison" },
        poison_cloud: { label: "Poison Cloud", cls: "badge-poison" },
        haunt: { label: "Haunt", cls: "badge-recon" },
        seize: { label: "Seize", cls: "badge-other" },
        frag_ment: { label: "FRAG/ment", cls: "badge-molly" },
        zero_point: { label: "ZERO/point", cls: "badge-recon" },
        nanoswarm: { label: "Nanoswarm", cls: "badge-molly" },
        cyber_cage: { label: "Cyber Cage", cls: "badge-other" },
        gravnet: { label: "GravNet", cls: "badge-other" },
        mosh_pit: { label: "Mosh Pit", cls: "badge-poison" },
        other: { label: "Utility", cls: "badge-other" },
    };

    window.formatAbility = function (slug) {
        return ABILITY_META[String(slug || "other").toLowerCase()] || ABILITY_META.other;
    };

    window.renderChargeBars = function (charges) {
        if (charges === null || charges === undefined || charges === "") return "";
        const n = Math.max(0, Math.min(3, Number(charges)));
        if (n === 0) return `<span class="meta-badge badge-charge" title="Tap / 0 Charge">TAP</span>`;
        let bars = "";
        for (let i = 1; i <= 3; i++) {
            bars += `<span class="hud-bar ${i <= n ? "on" : ""}"></span>`;
        }
        const label = n === 3 ? "FULL" : `${n} BAR`;
        return `<span class="meta-badge badge-charge" title="${label} Charge">${bars}<span class="hud-lbl">${label}</span></span>`;
    };

    window.renderBounceDiamonds = function (bounces) {
        if (bounces === null || bounces === undefined || bounces === "") return "";
        const n = Math.max(0, Math.min(2, Number(bounces)));
        let icons = "";
        for (let i = 1; i <= 2; i++) {
            icons += `<span class="hud-diamond ${i <= n ? "on" : ""}"></span>`;
        }
        return `<span class="meta-badge badge-bounce" title="${n} Bounce(s)">${icons}<span class="hud-lbl">${n}B</span></span>`;
    };

    window.renderPinMethodBadge = function (lineup) {
        if (lineup.verified || lineup.pin_method === "manual") {
            return `<span class="meta-badge badge-verified" title="Verified / manually adjusted pin">✓ VERIFIED</span>`;
        }
        if (lineup.pin_method === "cv_snapped") {
            const sc = Math.round((Number(lineup.cv_score || 0)) * 100);
            return `<span class="meta-badge badge-cv" title="Exact OpenCV minimap match (${sc}%)">◎ CV SNAPPED</span>`;
        }
        if (lineup.pin_method === "gemini_grid") {
            return `<span class="meta-badge badge-ai" title="Localized by Gemini Vision on official callout grid">✦ AI GRID</span>`;
        }
        return `<span class="meta-badge badge-est" title="Estimated from official callout — drag in Edit Pins to fine-tune">≈ CALLOUT EST</span>`;
    };

    window.ALL_MAPS = [
        { slug: "ascent", name: "Ascent" },
        { slug: "bind", name: "Bind" },
        { slug: "breeze", name: "Breeze" },
        { slug: "haven", name: "Haven" },
        { slug: "icebox", name: "Icebox" },
        { slug: "lotus", name: "Lotus" },
        { slug: "pearl", name: "Pearl" },
        { slug: "split", name: "Split" },
        { slug: "sunset", name: "Sunset" },
        { slug: "fracture", name: "Fracture" },
        { slug: "abyss", name: "Abyss" },
        { slug: "corrode", name: "Corrode" },
        { slug: "summit", name: "Summit" },
    ];
})();
