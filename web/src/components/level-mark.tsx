import type { Level } from "@/scene/pack";

export const LEVEL_NAMES: Record<Level, string> = {
  easy: "Easy",
  medium: "Medium",
  hard: "Hard",
  expert: "Expert",
};

/** The signs of North America: circle, square, diamond and two diamonds. */
export function LevelMark({ level }: { level: Level }) {
  return (
    <svg
      viewBox={level === "expert" ? "0 0 20 12" : "0 0 12 12"}
      className={level === "expert" ? "h-3 w-5 shrink-0" : "size-3 shrink-0"}
      aria-hidden="true"
    >
      {level === "easy" && <circle cx="6" cy="6" r="5" fill="#16964a" />}
      {level === "medium" && <rect x="1.2" y="1.2" width="9.6" height="9.6" rx="1" fill="#2462f0" />}
      {level === "hard" && <path d="M6 0l6 6-6 6-6-6z" fill="#141e2c" />}
      {level === "expert" && <path d="M5 1l5 5-5 5-5-5zM15 1l5 5-5 5-5-5z" fill="#141e2c" />}
    </svg>
  );
}
