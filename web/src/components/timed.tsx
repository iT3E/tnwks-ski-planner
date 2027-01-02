import { spokenTimes } from "@/lib/words";

/** A text with a time in it, such as "2 h 15". A screen reader gets the time in full words. */
export function Timed({ text }: { text: string }) {
  const spoken = spokenTimes(text);
  if (spoken === text) return text;
  return (
    <>
      <span aria-hidden="true">{text}</span>
      <span className="sr-only">{spoken}</span>
    </>
  );
}
