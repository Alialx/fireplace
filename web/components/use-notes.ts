import { useCallback, useRef } from "react";

/** The notes panel, and a way to bring it into view on a small screen, where it is below the map. */
export function useNotes() {
  const notes = useRef<HTMLElement>(null);
  const show = useCallback(() => {
    const top = notes.current!.getBoundingClientRect().top;
    if (top >= 0 && top < window.innerHeight * 0.7) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    notes.current!.scrollIntoView({ behavior: still ? "auto" : "smooth" });
  }, []);
  return { notes, show };
}
