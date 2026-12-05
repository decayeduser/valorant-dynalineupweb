// 28 Curated VCT Pro, Sova Lineup, Dot & Classic Valorant Crosshairs + Canvas Renderer

const crosshairsData = [
    // ── VCT Pros ─────────────────────────────────────────────────────────────
    { name: "Leo", team: "FNC · Sova", category: "sova", code: "0;s;1;P;h;0;0l;3;0o;0;0a;1;0f;0;1b;0" },
    { name: "RieNs", team: "TH · Sova", category: "sova", code: "0;P;c;5;h;0;0l;4;0o;1;0a;1;0f;0;1b;0" },
    { name: "Sacy", team: "SEN · Sova", category: "sova", code: "0;P;h;0;0t;1;0l;4;0o;1;0a;1;0f;0;1b;0" },
    { name: "Chronicle", team: "FNC · Flex", category: "pro", code: "0;P;c;7;o;1;f;0;0t;1;0l;3;0v;3;0g;1;0o;2;0a;1;0f;0;1b;0" },
    { name: "TenZ", team: "SEN · Pro", category: "pro", code: "0;s;1;P;c;5;h;0;0l;4;0o;2;0a;1;0f;0;1b;0;S;c;4;o;1" },
    { name: "aspas", team: "MIBR · Duelist", category: "pro", code: "0;P;c;5;o;1;d;1;z;3;f;0;0b;0;1b;0" },
    { name: "Derke", team: "VIT · Duelist", category: "pro", code: "0;s;1;P;o;1;d;1;f;0;s;0;0t;0;0l;1;0o;0;0a;1;0f;0;1t;0;1l;1;1o;0;1a;1;1m;0;1f;0" },
    { name: "Demon1", team: "VCT · Pro", category: "pro", code: "0;s;1;P;o;1;f;0;0t;1;0l;3;0o;2;0a;1;0f;0;1b;0" },
    { name: "ZmjjKK", team: "EDG · Duelist", category: "pro", code: "0;p;0;P;u;000000FF;o;1;d;1;z;1;f;0;s;0;0t;0;0l;4;0v;2;0o;0;0a;1;0f;0;1b;0" },
    { name: "Zekken", team: "SEN · Duelist", category: "pro", code: "0;s;1;P;c;8;u;D099E2FF;o;1;d;1;b;1;0l;0;0o;0;0a;0;0f;0;1b;0" },
    { name: "Alfajer", team: "FNC · Sentinel", category: "pro", code: "0;s;1;P;c;5;o;1;d;1;z;3;0b;0;1b;0" },
    { name: "Less", team: "VIT · Sentinel", category: "pro", code: "0;P;o;0;0t;1;0l;2;0o;0;0a;1;0f;0;1b;0" },
    { name: "nAts", team: "TL · Sentinel", category: "pro", code: "0;P;c;1;o;1;0t;1;0l;2;0o;2;0a;1;0f;0;1b;0" },
    { name: "f0rsakeN", team: "PRX · Flex", category: "pro", code: "0;s;1;P;o;1;0t;1;0l;1;0o;4;0a;1;0f;0;1t;1;1l;1;1o;3;1a;0;1m;0;1f;0" },
    { name: "t3xture", team: "GEN · Duelist", category: "pro", code: "0;P;c;5;h;0;0l;3;0o;2;0a;1;0f;0;1b;0" },
    { name: "Boaster", team: "FNC · IGL", category: "pro", code: "0;s;1;P;c;1;o;1;d;1;0l;0;0o;2;0a;1;0f;0;1t;0;1l;0;1o;0;1a;0" },
    { name: "cNed", team: "EMEA · OP", category: "pro", code: "0;P;h;0;f;0;0l;5;0o;0;0a;1;0f;0;1b;0" },
    { name: "yay", team: "VCT · Chamber", category: "pro", code: "0;P;h;0;f;0;0l;4;0o;0;0a;1;0f;0;1b;0" },
    { name: "Crashies", team: "NA · Sova", category: "sova", code: "0;s;1;P;c;1;h;0;f;0;0l;4;0o;2;0a;1;0f;0;1b;0" },
    { name: "Trent", team: "G2 · Sova", category: "sova", code: "0;P;c;5;h;0;0l;3;0o;1;0a;1;0f;0;1b;0" },

    // ── Sova & Utility Lineup Crosshairs ─────────────────────────────────────
    { name: "Sova Full-Lineup Cross", team: "Lineup Guide", category: "sova", code: "0;P;c;5;o;1;0t;1;0l;10;0o;2;0a;1;0f;0;1b;0" },
    { name: "Sky Alignment Thin", team: "Lineup Guide", category: "sova", code: "0;P;c;1;h;0;0t;1;0l;8;0o;1;0a;1;0f;0;1b;0" },
    { name: "Viper Molly Precision", team: "Lineup Guide", category: "sova", code: "0;P;c;1;o;1;d;1;z;2;0t;1;0l;5;0o;3;0a;1;0f;0;1b;0" },

    // ── Precision Dots ───────────────────────────────────────────────────────
    { name: "ScreaM Dot", team: "Classic Dot", category: "dot", code: "0;s;1;P;c;5;o;1;d;1;z;3;0t;6;0l;0;0a;1;0f;0;1b;0" },
    { name: "Micro White Dot", team: "Precision Dot", category: "dot", code: "0;P;c;0;o;1;d;1;z;2;0b;0;1b;0" },
    { name: "High-Contrast Red Dot", team: "Precision Dot", category: "dot", code: "0;P;c;7;o;1;d;1;z;3;0b;0;1b;0" },

    // ── Classic All-Rounders ─────────────────────────────────────────────────
    { name: "Classic Emerald", team: "All-Rounder", category: "classic", code: "0;P;c;1;h;0;0l;4;0o;2;0a;1;0f;0;1b;0" },
    { name: "Kuron Crimson", team: "All-Rounder", category: "classic", code: "0;P;c;7;h;0;f;0;0l;3;0o;2;0a;1;0f;0;1b;0" }
];

function drawValorantCrosshair(canvas, code) {
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const width = canvas.width;
    const height = canvas.height;
    ctx.clearRect(0, 0, width, height);

    let c = 0, h = 1, t = 0.75, o = 1, d = 0, z = 2;
    let i_b = 1, i_t = 2, i_l = 6, i_o = 3;
    let o_b = 0, o_t = 2, o_l = 2, o_o = 10;

    try {
        const p = code.split(";");
        for (let i = 0; i < p.length; i++) {
            if (p[i] === "S" || p[i] === "A") break;
            if (p[i] === "c") c = parseInt(p[i + 1], 10);
            if (p[i] === "h") h = parseInt(p[i + 1], 10);
            if (p[i] === "t") t = parseFloat(p[i + 1]);
            if (p[i] === "o") o = parseFloat(p[i + 1]);
            if (p[i] === "d") d = parseInt(p[i + 1], 10);
            if (p[i] === "z") z = parseFloat(p[i + 1]);

            if (p[i] === "0b") i_b = parseInt(p[i + 1], 10);
            if (p[i] === "0t") i_t = parseFloat(p[i + 1]);
            if (p[i] === "0l") i_l = parseFloat(p[i + 1]);
            if (p[i] === "0o") i_o = parseFloat(p[i + 1]);

            if (p[i] === "1b") o_b = parseInt(p[i + 1], 10);
            if (p[i] === "1t") o_t = parseFloat(p[i + 1]);
            if (p[i] === "1l") o_l = parseFloat(p[i + 1]);
            if (p[i] === "1o") o_o = parseFloat(p[i + 1]);
        }

        const colors = ["#FFFFFF", "#00FF00", "#ADFF2F", "#7FFF00", "#FFFF00", "#00FFFF", "#FF69B4", "#FF4655"];
        let color = colors[c] || "#00FFFF";

        for (let i = 0; i < p.length; i++) {
            if (p[i] === "S" || p[i] === "A") break;
            if (p[i] === "u" && p[i + 1]) {
                const hex = p[i + 1].slice(0, 6);
                if (/^[0-9A-Fa-f]{6}$/.test(hex)) color = "#" + hex;
            }
        }

        const scale = 2.6;
        z *= scale; o *= Math.max(1, scale * 0.5);
        i_t *= scale; i_l *= scale; i_o *= scale;
        o_t *= scale; o_l *= scale; o_o *= scale;

        const cx = width / 2;
        const cy = height / 2;

        function drawRect(x, y, w, hr, fill) {
            ctx.fillStyle = fill;
            ctx.fillRect(Math.round(x - w / 2), Math.round(y - hr / 2), Math.max(1, Math.round(w)), Math.max(1, Math.round(hr)));
        }

        if (d === 1) {
            if (h === 1) drawRect(cx, cy, z + o * 2, z + o * 2, `rgba(0,0,0,${t})`);
            drawRect(cx, cy, z, z, color);
        }

        if (i_b === 1 && i_l > 0 && i_t > 0) {
            const dl = (ox, oy, w, hr) => {
                if (h === 1) drawRect(cx + ox, cy + oy, w + o * 2, hr + o * 2, `rgba(0,0,0,${t})`);
                drawRect(cx + ox, cy + oy, w, hr, color);
            };
            dl(0, -i_o - i_l / 2, i_t, i_l);
            dl(0, i_o + i_l / 2, i_t, i_l);
            dl(-i_o - i_l / 2, 0, i_l, i_t);
            dl(i_o + i_l / 2, 0, i_l, i_t);
        }

        if (o_b === 1 && o_l > 0 && o_t > 0) {
            const dl = (ox, oy, w, hr) => {
                if (h === 1) drawRect(cx + ox, cy + oy, w + o * 2, hr + o * 2, `rgba(0,0,0,${t})`);
                drawRect(cx + ox, cy + oy, w, hr, color);
            };
            dl(0, -o_o - o_l / 2, o_t, o_l);
            dl(0, o_o + o_l / 2, o_t, o_l);
            dl(-o_o - o_l / 2, 0, o_l, o_t);
            dl(o_o + o_l / 2, 0, o_l, o_t);
        }
    } catch (err) {
        console.error("Failed to parse crosshair code.", err);
    }
}
