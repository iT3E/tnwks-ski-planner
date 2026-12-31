// The words of the page, from the numbers of the server. Nothing here decides
// a pick: rules.py on the server does.

export const CENTERS = {
  ecmwf: "Europe",
  noaa: "United States",
  canada: "Canada",
  dwd: "Germany",
  ukmo: "United Kingdom",
};
export const KEYS = Object.keys(CENTERS);

const none = (v) => v === null || v === undefined;
export const cm = (v) =>
  none(v) ? "no data" : (v >= 10 ? Math.round(v) : Math.round(v * 10) / 10) + " cm";
export const meters = (v) => (none(v) ? "no data" : Math.round(v).toLocaleString("en-US") + " m");
export const degrees = (v) =>
  none(v) ? "no data" : (Math.round(v * 10) / 10 + " °C").replace("-", "\u2212");
export const wind = (v) => (none(v) ? "no data" : Math.round(v) + " km/h");
export const duration = (min) => {
  if (none(min)) return "not known";
  const h = Math.floor(min / 60);
  const m = min % 60;
  if (!h) return m + " min";
  return m ? h + " h " + String(m).padStart(2, "0") : h + " h";
};

const words = (date, options) =>
  new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...options }).format(
    new Date(date + "T12:00:00Z"),
  );
export const weekday = (date) => words(date, { weekday: "short" });
export const dayNumber = (date) => words(date, { day: "numeric" });
export const longDay = (date) => words(date, { weekday: "long", day: "numeric", month: "long" });

export const ago = (iso, now = Date.now()) => {
  const min = Math.max(0, Math.round((now - Date.parse(iso)) / 60000));
  if (min < 60) return min + " min ago";
  const h = Math.round(min / 60);
  return h < 48 ? h + " h ago" : Math.round(h / 24) + " days ago";
};
export const clock = (iso) =>
  new Intl.DateTimeFormat("en-GB", {
    timeZone: "America/Los_Angeles",
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso)) + ", Pacific time";

// The two first texts come from the design, section 4.1.2. The others are for
// an input that the app lacks.
export const NO_PICK = {
  no_new_snow: ["No resort gets much new snow", "The resorts follow in the order of the drive."],
  no_resort_in_limits: ["No resort fits each limit", "Raise a limit, or choose another day."],
  no_open_resort: ["No resort is open", "Each resort in the limits says that it is closed."],
  drives_not_known: ["Drives not known", "Our router gave no answer, so there is no pick. Try again in a minute."],
  no_forecast: ["No forecast for this day", "No weather center gave a value for a resort in the limits."],
  forecasts_too_old: ["The forecasts are too old", "There is no pick until the next read of the weather centers works."],
  no_people: ["Nobody drives yet", "Add a start and a drive limit, and the app makes the call."],
};

export const STATE = {
  in_the_limit: "in the limit",
  close_to_the_limit: "close to the limit",
  over_the_limit: "over the limit",
  not_known: "drive not known",
};

export const STEPS = {
  open_status_not_known: "Open status not known",
  pass_status_not_known: "Pass status not known",
  report_old_or_contradicts_itself: "The report of the resort is old or contradicts itself",
  missed_yesterday: "Yesterday's forecast missed by more than a factor of two",
};

export const capital = (word) => word[0].toUpperCase() + word.slice(1);

// Plain words for the level of confidence, and for each step down.
const UNKNOWN = {
  open_status_not_known: "if the resort is open",
  pass_status_not_known: "if the passes are open",
};
export function confidenceText(call) {
  const steps = call.confidence_steps;
  const unknown = steps.filter((x) => UNKNOWN[x]).map((x) => UNKNOWN[x]);
  const other = steps.filter((x) => !UNKNOWN[x]).map((x) => STEPS[x] + ".");
  const said = [];
  if (steps.length && call.confidence_before_steps !== call.confidence)
    said.push("The forecasts alone would give " + call.confidence_before_steps + ".");
  if (unknown.length) said.push("The app cannot check yet " + unknown.join(", or ") + ".");
  return [...said, ...other].join(" ");
}

export const REMOVED = {
  closed: "closed",
  over_limit: "past a limit",
  drive_not_known: "drive not known",
};

// How old the file is: "new", "old" or "too_old". The limits are the server's.
// What the page can say about the report of a resort. A report with no time is
// old, because nobody can tell that it is new.
export function reportOf(report, oldAfterHours, now = Date.now()) {
  if (report.state !== "read") return { kind: "link_only" };
  const f = report.fields ?? {};
  if (!Object.keys(f).length) return { kind: "missing" };
  if (none(f.time) || now - Date.parse(f.time) > oldAfterHours * 3600000) return { kind: "old", time: f.time };
  return { ...f, kind: "read" };
}

export function freshness(data, now = Date.now()) {
  const hours = (now - Date.parse(data.run_at)) / 3600000;
  if (hours > data.too_old_after_hours) return "too_old";
  return hours > data.old_after_hours ? "old" : "new";
}

// The time of the run behind a vote. A file without this field is good too.
export function runOf(vote, now = Date.now()) {
  if (!vote.source_time) return "not known";
  const guess = vote.source_time_basis === "estimated" ? ". Our estimate, because the source gives no time" : "";
  return ago(vote.source_time, now) + ", " + clock(vote.source_time) + guess;
}

export const arrived = (row) => KEYS.filter((k) => row.votes[k]).length;

// Level 2: three reasons for a resort and one against it. Each one leads to
// its factor.
export function why(resort, row, call, names) {
  const rank = call?.ranking.find((r) => r.id === resort.id);
  const backers = rank?.backers ?? [];
  const fits = (call?.ranking ?? []).filter((r) => !r.removed && r.median_cm !== null);
  const more = fits
    .filter((r) => r.id !== resort.id && r.median_cm > (row.median_cm ?? 0))
    .sort((a, b) => b.median_cm - a.median_cm);
  const own = call?.drives[0];
  const kept = (call?.ranking ?? []).filter((r) => r.kept).length;

  const snowText = () => {
    if (!rank || rank.removed || row.median_cm === null)
      return "The median of the centers, at the middle height";
    if (!more.length) return "The most of all resorts in the limits";
    return more.length === 1
      ? "1 resort in the limits gets more"
      : more.length + " resorts in the limits get more";
  };
  const driveText = () => {
    if (!own) return "Add where you start";
    if (call.pick === resort.id && kept > 1)
      return "Of " + kept + " resorts with enough backers, this one has the shortest longest drive";
    return "It is " + STATE[own.state[resort.id]];
  };
  return {
    list: [
      {
        key: "votes",
        head:
          !rank || rank.removed
            ? arrived(row) + " of 5 weather centers have a value"
            : backers.length + " of " + arrived(row) + " weather centers put it near their best",
        text: backers.length
          ? backers.map((k) => CENTERS[k]).join(", ")
          : "No center backs it for this day",
      },
      { key: "weather", head: cm(row.median_cm) + " of new snow by 07:00", text: snowText() },
      {
        key: "drive",
        head: own ? "Your drive: " + duration(own.minutes?.[resort.id]) : "Drive not known",
        text: driveText(),
      },
    ],
    against: against(resort, row, more, names),
  };
}

const STRONG_WIND = 50;

function against(resort, row, more, names) {
  if (row.snow_line_m !== null && row.snow_line_m > resort.base_m)
    return {
      key: "weather",
      head: "Rain is likely at the base",
      text: "Snow line near " + meters(row.snow_line_m) + ", base at " + meters(resort.base_m),
    };
  if (row.wind_kmh !== null && row.wind_kmh >= STRONG_WIND)
    return {
      key: "weather",
      head: "Strong wind, up to " + wind(row.wind_kmh),
      text: "Wind can stop lifts and move the new snow",
    };
  if (more[0] && more[0].median_cm - (row.median_cm ?? 0) >= 2)
    return {
      key: "votes",
      head: names[more[0].id] + " gets more: " + cm(more[0].median_cm),
      text: "The pick is close to the best for most centers. It is not always the most snow",
    };
  return {
    key: "station",
    head: "Open status not known",
    text: "Look at the page of the resort before you drive",
  };
}

// Neighbor steps of the slider with the same answer, as one part.
export function parts(list) {
  const out = [];
  list.forEach((one, i) => {
    const last = out[out.length - 1];
    if (last && last.pick === one.pick && last.reason === one.reason) last.to = i;
    else out.push({ from: i, to: i, pick: one.pick, reason: one.reason });
  });
  return out;
}

const SIDES = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];
// The camera looks along the bearing, so it sees the other side.
export const side = (bearing) => SIDES[Math.round(((((bearing + 180) % 360) + 360) % 360) / 45) % 8];

// How white the ground is for an amount of new snow. The legend uses it too.
export const whiteness = (v) => (v <= 0 ? 0 : Math.min(1, 0.15 + 0.85 * Math.sqrt(v / 30)));

export const snowAt = (table, height) => {
  if (!table) return null;
  if (height <= table[0][0]) return table[0][1];
  for (let i = 1; i < table.length; i++) {
    const [h1, v1] = table[i - 1];
    const [h2, v2] = table[i];
    if (height <= h2) return v1 + ((v2 - v1) * (height - h1)) / (h2 - h1);
  }
  return table[table.length - 1][1];
};
