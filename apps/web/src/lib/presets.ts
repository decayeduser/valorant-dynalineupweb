import type { Vec3 } from "@dvalolineup/api-types";

export interface TargetPreset {
  label: string;
  tag: string;
  position: Vec3;
}

export const MAP_TARGET_PRESETS: Record<string, TargetPreset[]> = {
  ascent: [
    { label: "Default Gen Plant", tag: "POST-PLANT", position: [-1.4, 0.04, 2.2] },
    { label: "Dice Front Plant", tag: "POST-PLANT", position: [2.2, 0.04, 3.0] },
    { label: "Back-Site Recon Wall", tag: "INFO", position: [-2.5, 4.4, -9.8] },
    { label: "Behind Generator", tag: "CLEAR", position: [-1.3, 0.04, -4.0] },
    { label: "Heaven Window", tag: "INFO", position: [14.2, 3.6, -4.5] },
    { label: "Hell Under Rafters", tag: "CLEAR", position: [15.8, 0.04, -3.5] },
    { label: "Tree Doorway", tag: "DELAY", position: [-10.0, 0.04, -5.0] },
    { label: "A Main Choke", tag: "DEFENSE", position: [3.4, 0.04, 8.2] },
  ],
};
