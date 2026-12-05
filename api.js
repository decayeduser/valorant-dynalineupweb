// Shared API client, clip/frame URL resolution, XSS sanitization, and tactical badge helpers.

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

    window.resolveMediaUrl = function (path) {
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
            clip_url: window.resolveMediaUrl(raw.clip_url),
            frames: {
                stand: window.resolveMediaUrl(frames.stand),
                aim: window.resolveMediaUrl(frames.aim),
                land: window.resolveMediaUrl(frames.land),
            },
        });
    }

    window.loadAllLineups = async function (params = {}) {
        const staticList = Array.isArray(window.lineupsData)
            ? window.lineupsData.map(normalizeLineup)
            : [];
        const qs = new URLSearchParams();
        if (params.map) qs.set("map", params.map);
        if (params.agent) qs.set("agent", params.agent);
        if (params.ability) qs.set("ability", params.ability);
        if (params.side) qs.set("side", params.side);
        qs.set("limit", String(params.limit || 1000));

        try {
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 7500);
            const data = await window.apiFetch(`/api/lineups?${qs.toString()}`, {
                signal: controller.signal,
            });
            clearTimeout(timer);
            const live = Array.isArray(data.lineups) ? data.lineups.map(normalizeLineup) : [];
            const seen = new Set(live.map((x) => x.id));
            const merged = live.concat(staticList.filter((x) => !seen.has(x.id)));
            return { lineups: merged, online: true, liveCount: live.length };
        } catch (err) {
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
        if (n === 0) return `<span class="meta-badge badge-charge">TAP</span>`;
        let bars = "";
        for (let i = 1; i <= 3; i++) {
            bars += `<span class="hud-bar ${i <= n ? "on" : ""}"></span>`;
        }
        return `<span class="meta-badge badge-charge">${bars}<span>${n === 3 ? "FULL" : `${n}B`}</span></span>`;
    };

    window.renderBounceDiamonds = function (bounces) {
        if (bounces === null || bounces === undefined || bounces === "") return "";
        const n = Math.max(0, Math.min(2, Number(bounces)));
        let icons = "";
        for (let i = 1; i <= 2; i++) {
            icons += `<span class="hud-diamond ${i <= n ? "on" : ""}"></span>`;
        }
        return `<span class="meta-badge badge-bounce">${icons}<span>${n}</span></span>`;
    };

    window.renderFreshnessBadge = function (uploadDate) {
        const ud = String(uploadDate || "");
        if (ud.length >= 4 && /^\d{4}/.test(ud)) {
            return `<span class="meta-badge badge-fresh">${ud.slice(0, 4)} Patch</span>`;
        }
        return "";
    };
})();
