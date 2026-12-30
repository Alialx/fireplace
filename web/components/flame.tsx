export type FlameKind = "test" | "repair" | "check" | "chosen" | "passed" | "rejected" | "hello";

const COLOURS: Record<FlameKind, [string, string]> = {
  test: ["#8f74ee", "#d9cffc"],
  hello: ["#8f74ee", "#d9cffc"],
  repair: ["#f0792b", "#ffd27a"],
  check: ["#2fa574", "#c4f0db"],
  chosen: ["#f4b72f", "#fff0b8"],
  passed: ["#b9b6c9", "#e9e7f1"],
  rejected: ["#8a879b", "#d5d3de"],
};
const INK = { stroke: "#1d1b3b", strokeWidth: 3, strokeLinecap: "round", strokeLinejoin: "round" } as const;

const isAsleep = (kind: FlameKind) => kind === "passed" || kind === "rejected";

/** A Sprite, drawn as a small flame with the tool for its job. */
export function Flame({ kind }: { kind: FlameKind }) {
  return (
    <svg className={isAsleep(kind) ? "flame asleep" : "flame"} viewBox="0 0 76 76" aria-hidden="true">
      <FlameDrawing kind={kind} />
    </svg>
  );
}

/** The agents in the home Sprite. They are not flames, because a flame always means a temporary Sprite. */
export function HomeAgent({ kind }: { kind: "cartographer" | "sentinel" | "researcher" }) {
  return (
    <svg className="flame asleep" viewBox="0 0 76 76" aria-hidden="true">
      {kind === "cartographer" && (
        <>
          <path d="M8 18 L28 10 L48 18 L68 10 V58 L48 66 L28 58 L8 66Z" fill="#dff0df" {...INK} />
          <path d="M28 10 V58 M48 18 V66" {...INK} strokeWidth={1.8} opacity={0.45} />
          <path d="M14 30 q8 -8 14 -3 t14 2" fill="none" {...INK} stroke="#c4233b" strokeWidth={2.4} strokeDasharray="1 5" />
          <path d="M58 34 C51 26 52 18 58 18 C64 18 65 26 58 34Z" fill="#e5484d" {...INK} strokeWidth={2.4} />
          <path d="M31 43 v1.500 M45 43 v1.500 M33 50 q5 5 10 0" fill="none" {...INK} strokeWidth={2.6} />
        </>
      )}
      {kind === "sentinel" && (
        <>
          <path d="M26 17 C26 2 50 2 50 17" fill="none" {...INK} />
          <path d="M20 26 L27 16 H49 L56 26Z" fill="#6b4fd8" {...INK} />
          <path d="M22 26 H54 L57 62 H19Z" fill="#ffe39a" {...INK} />
          <path d="M15 62 H61 V70 H15Z" fill="#6b4fd8" {...INK} />
          <path d="M4 36 L11 39 M3 50 H11 M72 36 L65 39 M73 50 H65" {...INK} stroke="#f0a02b" />
          <path d="M31 42 v1.500 M45 42 v1.500 M33 49 q5 5 10 0" fill="none" {...INK} strokeWidth={2.6} />
        </>
      )}
      {kind === "researcher" && (
        <>
          <path d="M14 12 Q14 6 20 6 H60 V62 H20 Q14 62 14 68Z" fill="#4f7fd6" {...INK} />
          <path d="M14 68 Q14 62 20 62 H60 V72 H19 Q14 72 14 68Z" fill="#fff" {...INK} />
          <path d="M46 6 V24 L51 19 L56 24 V6Z" fill="#f4b72f" {...INK} strokeWidth={2.4} />
          <g fill="#fff" {...INK} strokeWidth={2.4}><circle cx="30" cy="38" r="7" /><circle cx="46" cy="38" r="7" /></g>
          <path d="M37 38 h2 M30 37.500 v1.500 M46 37.500 v1.500 M33 51 q5 4 10 0" fill="none" {...INK} strokeWidth={2.6} />
        </>
      )}
    </svg>
  );
}

/** The orchestrator is a fireplace: the place the flames come from. */
export function Hearth() {
  return (
    <svg className="flame asleep" viewBox="0 0 76 76" aria-hidden="true">
      <path d="M12 24 H64 V70 H12Z" fill="#a99be6" {...INK} />
      <path d="M6 12 H70 V24 H6Z" fill="#8a5a3b" {...INK} />
      <path d="M12 39 H20 M12 54 H20 M56 39 H64 M56 54 H64" {...INK} strokeWidth={2} />
      <path d="M20 70 V34 H56 V70Z" fill="#ffe9c9" {...INK} />
      <path d="M39 38 C41 47 51 50 51 60 C51 67 46 70 38 70 C30 70 25 67 25 60 C25 54 29 52 30 47 C33 49 34 51 34 53 C37 49 38 44 39 38Z" fill="#f0792b" />
      <path d="M38 54 C40 58 44 60 44 64 C44 68 42 70 38 70 C34 70 32 68 32 64 C32 60 37 58 38 54Z" fill="#ffd27a" />
    </svg>
  );
}

export function FlameDrawing({ kind }: { kind: FlameKind }) {
  const [outer, inner] = COLOURS[kind];
  return (
    <>
      <g className="body">
        {kind === "chosen" ? (
          <path d="M36 5 L45 26 L68 28 L51 43 L56 66 L36 54 L16 66 L21 43 L4 28 L27 26Z" fill={outer} {...INK} />
        ) : (
          <>
            <path d="M34 4 C38 17 58 25 58 46 C58 62 47 71 34 71 C21 71 10 62 10 46 C10 35 17 31 19 20 C25 23 27 28 28 32 C32 24 33 14 34 4Z" fill={outer} {...INK} />
            <path d="M34 35 C38 43 48 46 48 56 C48 64 42 67 34 67 C26 67 20 64 20 56 C20 47 31 45 34 35Z" fill={inner} />
          </>
        )}
        <g transform={kind === "chosen" ? "translate(2 -14)" : undefined} fill="none" {...INK} strokeWidth={2.6}>
          {isAsleep(kind)
            ? <path d="M24 52 q3 3 6 0 M38 52 q3 3 6 0 M31 60 h6" />
            : <path d="M27 51 v1.5 M41 51 v1.5 M29 58 q5 5 10 0" />}
        </g>
      </g>
      {kind === "hello" && <path d="M57 47 Q66 45 68 33 M65 34 l3 -2 l4 2" fill="none" {...INK} />}
      {kind === "test" && <path d="M58 40 h10 M60.500 40 v8 l-6 14 q-1 4 3 4 h11 q4 0 3 -4 l-6 -14 v-8" fill="#fff" {...INK} strokeWidth={2.4} />}
      {kind === "repair" && <path d="M56 66 L65 49 q-5 -7 2 -12 l0 7 l5 1 l3 -5 q3 9 -6 12 L61 69 q-3 2 -5 -3Z" fill="#dfe3ee" {...INK} strokeWidth={2.4} />}
      {kind === "check" && <g {...INK} strokeWidth={2.6}><circle cx="62" cy="48" r="8.500" fill="#fff" /><path d="M56 55 L49 65" strokeWidth={4} /></g>}
    </>
  );
}
