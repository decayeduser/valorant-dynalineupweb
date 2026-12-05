import React, { Suspense } from "react";
import { LineupWorkspace } from "@/components/LineupWorkspace";

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-screen w-screen items-center justify-center bg-obsidian font-mono text-xs uppercase tracking-widest text-slate-400">
          Initializing 3D workspace...
        </div>
      }
    >
      <LineupWorkspace />
    </Suspense>
  );
}
