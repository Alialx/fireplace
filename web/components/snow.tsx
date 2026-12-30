const FLAKES = 42;

/** Spreads numbers evenly without chance, so the server and the browser draw the same snow. */
const spread = (index: number, step: number) => (index * step) % 1;

export function Snow() {
  return (
    <div className="snow" aria-hidden="true">
      {Array.from({ length: FLAKES }, (_, index) => {
        const size = 5 + Math.round(spread(index, 0.381) * 6);
        const seconds = 11 + Math.round(spread(index, 0.733) * 12);
        return (
          <i
            key={index}
            style={{
              left: `${Math.round(spread(index, 0.618) * 100)}%`,
              width: size,
              height: size,
              animationDuration: `${seconds}s`,
              animationDelay: `-${Math.round(spread(index, 0.271) * seconds)}s`,
            }}
          />
        );
      })}
    </div>
  );
}
