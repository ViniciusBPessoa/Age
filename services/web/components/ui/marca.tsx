"use client";

import { cx } from "./cx";

/** A marca do Age: uma parede com duas janelas, uma delas acesa. */
export function Marca({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={cx("h-6 w-6 shrink-0", className)}>
      <rect x="1" y="1" width="22" height="22" rx="5" className="fill-brand" />
      <rect x="5.5" y="5.5" width="5" height="13" rx="1.25" className="fill-surface" />
      <rect x="13.5" y="5.5" width="5" height="7" rx="1.25" className="fill-proposed" />
    </svg>
  );
}

/** Marca e nome. O nome já é o link para casa em quem o envolve. */
export function NomeDoAge({ className }: { className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-2.5", className)}>
      <Marca />
      <span className="font-voz text-2xl font-medium leading-none tracking-[-0.01em]">
        Age
      </span>
    </span>
  );
}
