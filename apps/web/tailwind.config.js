/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        obsidian: "#080d14",
        panel: "#0f1722",
        panelElevated: "#152030",
        valoRed: "#ff4655",
        valoCyan: "#38bdf8",
        valoSand: "#ece8e1",
      },
      fontFamily: {
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Monaco", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
};
