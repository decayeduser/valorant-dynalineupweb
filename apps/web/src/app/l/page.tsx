"use client";

import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, Loader2 } from "lucide-react";
import { solverApi } from "@/lib/api";

function SavedLineupRedirectInner() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const code = searchParams.get("c")?.trim() || "";
  const [error, setError] = useState<string | null>(
    code ? null : "Missing lineup share code (?c=<code>)."
  );

  useEffect(() => {
    if (!code) return;
    let active = true;
    solverApi
      .getSavedLineup(code)
      .then((saved) => {
        if (!active) return;
        const qs = new URLSearchParams({
          map: saved.map_slug,
          ability: saved.ability_id,
          mode: "stand-first",
          spot: saved.standing_spot_id,
          tx: saved.target[0].toFixed(3),
          ty: saved.target[1].toFixed(3),
          tz: saved.target[2].toFixed(3),
        });
        router.replace(`/?${qs.toString()}`);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Saved lineup not found.");
      });
    return () => {
      active = false;
    };
  }, [code, router]);

  if (error) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-obsidian p-6">
        <div className="max-w-sm rounded-xl border border-slate-700 bg-panel p-6 text-center shadow-2xl">
          <AlertCircle className="mx-auto h-7 w-7 text-valoRed" />
          <h1 className="mt-3 text-sm font-bold text-white">Lineup Link Not Found</h1>
          <p className="mt-1 text-xs text-slate-400">{error}</p>
          <Link
            href="/"
            className="mt-4 inline-block rounded-lg bg-valoRed px-4 py-2 text-xs font-bold uppercase tracking-wider text-white hover:bg-rose-500"
          >
            Open Calculator
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-screen w-screen flex-col items-center justify-center gap-3 bg-obsidian">
      <Loader2 className="h-6 w-6 animate-spin text-valoRed" />
      <span className="font-mono text-xs uppercase tracking-widest text-slate-400">
        Loading shared lineup...
      </span>
    </div>
  );
}

export default function SavedLineupRedirectPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-screen w-screen flex-col items-center justify-center gap-3 bg-obsidian">
          <Loader2 className="h-6 w-6 animate-spin text-valoRed" />
          <span className="font-mono text-xs uppercase tracking-widest text-slate-400">
            Loading shared lineup...
          </span>
        </div>
      }
    >
      <SavedLineupRedirectInner />
    </Suspense>
  );
}
