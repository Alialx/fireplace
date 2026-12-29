const DATE = { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" } as const;

export function Recorded({ map }: { map: { recordedAt: string; sourceUrl: string } }) {
  return (
    <p className="recorded">
      Recorded from a real run on {new Date(map.recordedAt).toLocaleDateString("en-GB", DATE)}.{" "}
      <a href={map.sourceUrl}>See the source on GitHub</a>
    </p>
  );
}
