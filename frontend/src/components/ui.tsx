"use client";

import type { ButtonHTMLAttributes, ReactNode } from "react";
import type { Status } from "@/lib/types";

export function Spinner() {
  return (
    <span
      aria-hidden
      className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent align-[-2px]"
    />
  );
}

type Variant = "primary" | "secondary" | "ghost";

export function Button({
  variant = "primary",
  loading = false,
  children,
  className = "",
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }) {
  const styles: Record<Variant, string> = {
    primary: "bg-brand text-white hover:bg-brand/90",
    secondary: "bg-navy text-white hover:bg-navy/90",
    ghost: "border border-navy/20 bg-white text-navy hover:bg-navy/5",
  };
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-50 ${styles[variant]} ${className}`}
    >
      {loading && <Spinner />}
      {children}
    </button>
  );
}

export function ErrorBox({ message, onClose }: { message: string; onClose?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      <span className="flex-1">{message}</span>
      {onClose && (
        <button onClick={onClose} className="font-semibold text-red-700" aria-label="Dismiss error">
          ✕
        </button>
      )}
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-2xl bg-white p-4 shadow-sm ring-1 ring-navy/10 ${className}`}>{children}</section>;
}

const BADGE: Record<Status, string> = {
  FLAG: "bg-red-600 text-white",
  OK: "bg-teal text-white",
  WARN: "bg-amber-500 text-navy",
  "N/A": "bg-gray-200 text-gray-700",
};

export function Badge({ status }: { status: Status }) {
  return <span className={`shrink-0 rounded-md px-2 py-0.5 text-xs font-bold tracking-wide ${BADGE[status]}`}>{status}</span>;
}
