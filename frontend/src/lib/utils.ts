import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function riskBadgeClass(level: string): string {
  switch (level) {
    case "extreme":
      return "bg-red-600 text-white border-red-500/60";
    case "very_high":
      return "bg-red-950/90 text-red-200 border-red-700/60";
    case "high":
      return "bg-orange-950/90 text-orange-200 border-orange-700/60";
    case "moderate":
      return "bg-amber-950/90 text-amber-200 border-amber-700/60";
    default:
      return "bg-emerald-950/90 text-emerald-200 border-emerald-700/60";
  }
}

export function downloadJson(data: unknown, filename: string) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
