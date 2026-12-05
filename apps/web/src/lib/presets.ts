import type { Vec3 } from "@dvalolineup/api-types";

export interface TargetPreset {
  label: string;
  tag: "A" | "B" | "MID";
  kind: string;
  position: Vec3;
}

/** Matches the canonical Ascent v2.1 multi-tier elevation model in generate_ascent_real.py. */
export function estimateMapFloorY(slug: string, wx: number, wz: number): number {
  if (slug !== "ascent") return 0.06;
  if (wx < -50.2 && wz >= -42.5 && wz <= -22.5) return -0.8;   // B Boat House
  if (wx <= -27.5 && wz >= -44.5 && wz <= -20.5) return 0.06;  // Sunken B Site
  if (wx >= 21.0 && wx <= 34.0 && wz >= -36.5 && wz <= -22.5) return 3.8; // A Garden
  if (wx >= 21.5 && wz >= -42.0 && wz <= 33.0) return 3.06;    // A Site / Main / Lobby / Wine / Tree
  if (wx >= 6.0 && wx < 21.5 && wz >= -10.0 && wz <= 28.5) return 3.0;    // Mid Catwalk / Mid Top
  if (wz < -20.5 && wx > -27.5 && wx <= 42.0) return 2.1;      // Defender Spawn / Market / Pizza
  return 1.2;                                                   // Mid Courtyard / Tiles / B Main / B Lobby / ATK Spawn
}

export const MAP_TARGET_PRESETS: Record<string, TargetPreset[]> = {
  ascent: [
    // A Site (upper sunlit tier y = 3.00m, Rafters y = 6.20m)
    { label: "A Default (Gen Front)", tag: "A", kind: "PLANT", position: [46.6, 3.06, -26.0] },
    { label: "A Dice / Double Box", tag: "A", kind: "PLANT", position: [49.8, 3.06, -26.6] },
    { label: "A Behind Generator", tag: "A", kind: "CLEAR", position: [41.8, 3.06, -26.0] },
    { label: "A Rafters (Heaven)", tag: "A", kind: "INFO", position: [49.5, 6.2, -35.2] },
    { label: "A Tree Doorway", tag: "A", kind: "DELAY", position: [34.2, 3.0, -14.8] },
    { label: "A Main Choke", tag: "A", kind: "DEF", position: [49.5, 3.0, -12.0] },
    // B Site (sunken tier y = 0.00m, B Main y = 1.20m)
    { label: "B Default (Center)", tag: "B", kind: "PLANT", position: [-39.6, 0.06, -28.0] },
    { label: "B Back-Site Switch", tag: "B", kind: "CLEAR", position: [-45.0, 0.06, -37.5] },
    { label: "B Boat House Door", tag: "B", kind: "INFO", position: [-48.8, 0.06, -32.8] },
    { label: "B Main Choke", tag: "B", kind: "DEF", position: [-31.0, 1.2, -16.0] },
    // Mid (Mid Courtyard y = 1.20m, Catwalk y = 3.00m, Market y = 2.10m)
    { label: "Mid Catwalk", tag: "MID", kind: "INFO", position: [12.5, 3.0, 2.0] },
    { label: "Mid Market Entry", tag: "MID", kind: "DELAY", position: [-2.0, 2.1, -27.2] },
  ],
};

export interface CameraBookmark {
  id: "full" | "a" | "mid" | "b";
  label: string;
  pos: Vec3;
  target: Vec3;
}

export const MAP_CAMERA_BOOKMARKS: Record<string, CameraBookmark[]> = {
  ascent: [
    { id: "full", label: "Full", pos: [0, 98, 110], target: [0, 2.5, -2] },
    { id: "b", label: "B Site", pos: [-64, 42, 16], target: [-36, 1.0, -26] },
    { id: "mid", label: "Mid", pos: [0, 48, 38], target: [2, 2.0, -4] },
    { id: "a", label: "A Site", pos: [74, 46, 20], target: [46, 3.5, -20] },
  ],
};
