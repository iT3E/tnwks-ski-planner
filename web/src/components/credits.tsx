import type { About } from "@/scene/pack";

function Link({ to, children }: { to: string; children: React.ReactNode }) {
  return (
    <a href={to} target="_blank" rel="noreferrer" className="underline underline-offset-2 hover:text-foreground">
      {children}
    </a>
  );
}

/** Where the map comes from. The licenses ask for this text on the page. */
export function Credits({ about }: { about: About }) {
  const date = new Intl.DateTimeFormat("en-US", { dateStyle: "long", timeZone: "UTC" }).format(
    new Date(about.map_date + "T12:00:00Z"),
  );
  return (
    <p className="text-xs leading-relaxed text-muted-foreground">
      Runs and lifts:{" "}
      <Link to="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</Link>, ODbL,
      as of {date}. The map can miss a run or have an old name.{" "}
      {!!about.left_out && (
        <>
          {about.left_out === 1 ? "1 line" : about.left_out + " lines"} that it marks as backcountry{" "}
          {about.left_out === 1 ? "is" : "are"} not shown.{" "}
        </>
      )}
      Terrain:{" "}
      <Link to="https://github.com/tilezen/joerd/blob/master/docs/attribution.md">
        Terrain Tiles
      </Link>
      , 3DEP data courtesy of the U.S. Geological Survey, drawn 1.4 times as tall.{" "}
      {about.trees && (
        <>
          Trees stand where USDA NAIP photos of {about.trees.photo_year} show them, and each tree is
          drawn.{" "}
        </>
      )}
      The moving chairs are a picture and do not say that a lift runs.
    </p>
  );
}
