// Static offline fallback & exported snapshot file.
// Live AI-scanned lineups are fetched dynamically from the Raspberry Pi 5 API (see api.js).
// You can also dump a static snapshot anytime with:
//   python3 -m scanner.cli export-js --out lineups.js

window.lineupsData = [];
const lineupsData = window.lineupsData;
