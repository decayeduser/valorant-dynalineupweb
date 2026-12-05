import type { Vec3 } from "@dvalolineup/api-types";

export interface TargetPreset {
  label: string;
  tag: "A" | "B" | "MID";
  kind: string;
  position: Vec3;
}

export const MAP_TARGET_PRESETS: Record<string, TargetPreset[]> = {
  ascent: [
    // A Site
    { label: "A Default (Gen Front)", tag: "A", kind: "PLANT", position: [46.6, 0.06, -26.0] },
    { label: "A Dice / Double Box", tag: "A", kind: "PLANT", position: [49.8, 0.06, -26.6] },
    { label: "A Behind Generator", tag: "A", kind: "CLEAR", position: [41.8, 0.06, -26.0] },
    { label: "A Rafters (Heaven)", tag: "A", kind: "INFO", position: [49.5, 3.2, -35.2] },
    { label: "A Tree Doorway", tag: "A", kind: "DELAY", position: [34.2, 0.0, -14.8] },
    { label: "A Main Choke", tag: "A", kind: "DEF", position: [49.5, 0.0, -12.0] },
    // B Site
    { label: "B Default (Center)", tag: "B", kind: "PLANT", position: [-39.6, 0.06, -28.0] },
    { label: "B Back-Site Switch", tag: "B", kind: "CLEAR", position: [-45.0, 0.06, -37.5] },
    { label: "B Boat House Door", tag: "B", kind: "INFO", position: [-48.8, 0.06, -32.8] },
    { label: "B Main Choke", tag: "B", kind: "DEF", position: [-31.0, 0.0, -17.5] },
    // Mid
    { label: "Mid Catwalk", tag: "MID", kind: "INFO", position: [12.5, 0.0, 2.0] },
    { label: "Mid Market Entry", tag: "MID", kind: "DELAY", position: [-2.0, 0.0, -27.2] },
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
    { id: "full", label: "Full", pos: [0, 96, 108], target: [0, 1.5, -2] },
    { id: "b", label: "B Site", pos: [-64, 42, 16], target: [-36, 1.5, -26] },
    { id: "mid", label: "Mid", pos: [0, 48, 38], target: [2, 1.5, -4] },
    { id: "a", label: "A Site", pos: [74, 42, 20], target: [46, 1.5, -20] },
  ],
};
