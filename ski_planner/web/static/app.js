// The pages. Each level is one address: #/, #/why/ID, #/factor/ID/KEY and
// #/source/ID/KEY. The starts stay in this browser, and go to our server for
// one answer only.
import * as say from "./model.js";
import { Ridge } from "./ridge.js";
import { TOWNS } from "./towns.js";

const $ = (id) => document.getElementById(id);
const READ_AGAIN_MS = 10 * 60000;
const MAX_STARTS = 6;
const AREA = { south: 41.5, north: 49.5, west: -125, east: -116 };

// --- small helpers ---------------------------------------------------------

// Text goes in as text, never as HTML.
function h(tag, props, ...children) {
  const e = document.createElement(tag);
  for (const [name, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) e.addEventListener(name.slice(2), value);
    else e.setAttribute(name === "className" ? "class" : name, value === true ? "" : value);
  }
  e.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return e;
}
function s(tag, props, ...children) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(props ?? {})) e.setAttribute(name, value);
  e.append(...children);
  return e;
}
const icon = (...paths) =>
  s("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, ...paths.map((d) => s("path", { d })));
const ICONS = {
  resorts: ["M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.500C5 14.800 12 21 12 21z", "M12 7v5M9.500 9.500h5"],
  mountain: ["M2.500 19 9 7l4 6 2.500-3.500L21.500 19z", "M7 10.800l2 1.700 2-1.700"],
  back: ["M3 19c5-1 6-5 9-9s5-5 9-5", "M3 13c3 0 5-1 7-3"],
  left: ["M4 9a9 9 0 1 1-1 5", "M4 4v5h5"],
  right: ["M20 9a9 9 0 1 0 1 5", "M20 4v5h-5"],
  up: ["M4 18h16", "M6 14 18 7"],
  theme: ["M12 3a9 9 0 1 0 0 18z", "M12 3a9 9 0 0 1 0 18"],
};

const memory = {
  get(key, other) {
    try {
      return JSON.parse(localStorage.getItem("ski." + key)) ?? other;
    } catch {
      return other;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem("ski." + key, JSON.stringify(value));
    } catch {
      // A private window can refuse. The page works until it closes.
    }
  },
};

// --- state -------------------------------------------------------------------

const state = {
  data: null,
  day: null,
  starts: memory.get("starts", []).filter((x) => x && Number.isFinite(x.lat) && Number.isFinite(x.limit_min)),
  call: null,
  problem: null,
  busy: false,
  flip: "snow",
};
const names = {};
const resortOf = (id) => state.data.resorts.find((r) => r.id === id);
const dayOf = () => state.data.days.find((d) => d.date === state.day);
const rowOf = (id) => dayOf().resorts.find((r) => r.id === id);
const isDark = () => document.documentElement.dataset.theme === "dark";

const answers = new Map();
let asking;
async function ask() {
  asking?.abort();
  state.problem = null;
  if (!state.starts.length || !dayOf()) {
    state.call = null;
    state.busy = false;
    return;
  }
  const body = JSON.stringify({
    date: state.day,
    starts: state.starts.map(({ lat, lon, limit_min }) => ({ lat, lon, limit_min })),
  });
  const known = answers.get(state.data.run_at + body);
  if (known) {
    state.call = known;
    state.busy = false;
    return;
  }
  const mine = (asking = new AbortController());
  state.busy = true;
  if (document.querySelector(".call")) render();
  try {
    const answer = await fetch("/api/call", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      signal: mine.signal,
    });
    const call = await answer.json();
    if (!answer.ok) throw new Error(call.error);
    // An answer with no drives is not worth to keep: the router can come back.
    if (call.reason !== "drives_not_known") answers.set(state.data.run_at + body, call);
    state.call = call;
  } catch (e) {
    if (mine.signal.aborted) return;
    state.call = null;
    state.problem = "The server gave no answer. Try again in a minute.";
  }
  state.busy = false;
}
async function change(act) {
  act();
  memory.set("starts", state.starts);
  await ask();
  render();
}

// --- level 1: the call ---------------------------------------------------------

const ridge = { canvas: null, art: null };
function art(resort, row, caption) {
  if (!ridge.canvas) {
    ridge.canvas = h("canvas", { role: "img" });
    ridge.art = new Ridge(ridge.canvas);
  }
  ridge.canvas.setAttribute("aria-label", "The land around " + resort.name + ", seen from the south");
  ridge.art.show(resort, say.tileHeight(row.snow_line_ft));
  return h(
    "a",
    { className: "art", href: "#/mountain/" + resort.id, "aria-label": "Turn the mountain: " + resort.name },
    ridge.canvas,
    h("p", { className: "key" }, caption),
  );
}

function days() {
  const best = state.data.days.map((d) => Math.max(0, ...d.resorts.map((r) => r.median_in ?? 0)));
  const top = Math.max(4, ...best);
  return h(
    "div",
    { className: "days", role: "group", "aria-label": "Ski day" },
    state.data.days.map((d, i) => {
      const fall = h("span", { className: "fall" });
      fall.style.height = Math.round((best[i] / top) * 24) + "px";
      return h(
        "button",
        {
          type: "button",
          "aria-pressed": String(d.date === state.day),
          "aria-label": say.longDay(d.date) + ", up to " + say.inches(best[i]) + " of new snow",
          onclick: () => change(() => (state.day = d.date)),
        },
        fall,
        h("span", { className: "floor" }),
        h("span", { className: "name" }, say.weekday(d.date)),
        h("span", { className: "sign" }, say.dayNumber(d.date)),
      );
    }),
  );
}

const nameClass = (name) =>
  "sign name" + (Math.max(...name.split(" ").map((w) => w.length)) > 8 ? " long" : "");

const marks = (row, backers) =>
  h(
    "span",
    { className: "votes", "aria-hidden": "true" },
    say.KEYS.map((k) => h("i", { className: backers.includes(k) ? "yes" : row.votes[k] ? "" : "none" })),
  );

const NOTICE = () =>
  h(
    "p",
    { className: "notice" },
    h("b", null, "This is a test version"),
    "The pick has no track record yet, and the app does not know if a resort is open. Look at the page of the resort before you drive.",
  );

function groupLine(id) {
  const { drives } = state.call;
  if (drives.length < 2) return null;
  return h(
    "ul",
    { className: "group" },
    drives.map((d, i) => h("li", null, (i ? "Person " + (i + 1) : "You") + ": " + say.STATE[d.state[id]])),
  );
}

function picked() {
  const { call } = state;
  const resort = resortOf(call.pick);
  const row = rowOf(call.pick);
  const own = call.drives[0];
  return [
    h("p", { className: "day-name" }, "Ski day: " + say.longDay(state.day)),
    h("h1", { className: nameClass(resort.name) }, resort.name),
    h(
      "div",
      { className: "backers numbers" },
      h("span", { className: "sign" }, call.backers.length + " of " + say.arrived(row)),
      h("span", null, "weather centers put it close to their best resort", marks(row, call.backers)),
    ),
    h(
      "dl",
      { className: "facts numbers" },
      h("div", null, h("dt", null, "New snow by 07:00"), h("dd", null, say.inches(row.median_in))),
      h("div", null, h("dt", null, "Your drive"), h("dd", null, say.duration(own.minutes[resort.id]))),
    ),
    zeroNote(resort.id),
    h("p", null, h("b", null, say.capital(call.confidence) + " confidence. "), say.confidenceText(call)),
    h("p", { className: "soft" }, "Your drive is " + say.STATE[own.state[resort.id]] + ", without traffic."),
    groupLine(resort.id),
    h(
      "div",
      { className: "actions" },
      h("a", { className: "main-button", href: "#/why/" + resort.id }, "Why this one"),
      h("a", { className: "second-button", href: "#/mountain/" + resort.id }, "Turn the mountain"),
    ),
    NOTICE(),
  ];
}

function noPick() {
  const { call } = state;
  const [head, more] = say.NO_PICK[call.reason] ?? ["No pick for this day", ""];
  return [
    h("p", { className: "day-name" }, "Ski day: " + say.longDay(state.day)),
    h("h1", { className: "sign name words" }, head),
    call.reason === "no_new_snow" &&
      h("p", null, "No median reaches " + say.inches(call.floor_in) + ". " + more),
    call.reason !== "no_new_snow" && more && h("p", null, more),
    call.nearest && h("p", null, "The nearest is ", h("a", { href: "#/why/" + call.nearest }, names[call.nearest]), "."),
    call.reason === "drives_not_known" &&
      h("button", { type: "button", className: "second-button", onclick: () => change(() => {}) }, "Try again"),
    NOTICE(),
  ];
}

function flip() {
  const { flips, pick } = state.call;
  const snow = flips.snow.length > 1;
  const mode = snow ? state.flip : "limit";
  const list = flips[mode];
  const own = state.starts[0].limit_min;
  const home = mode === "snow" ? 0 : list.findIndex((x) => x.limit_min === own);
  const parts = say.parts(list);
  const answer = h("div", { className: "answer", "aria-live": "polite" });
  const use = h("button", { type: "button", className: "main-button" }, "Use this limit");
  const bars = parts.map((p) => {
    const bar = h("i");
    bar.style.flexGrow = p.to - p.from + 1;
    return bar;
  });
  const show = (i) => {
    const one = list[i];
    const same = one.pick === pick && one.reason === state.call.reason;
    answer.className = "answer" + (same ? "" : " other");
    const change =
      mode === "snow"
        ? i === 0
          ? "With the forecast as it is"
          : "With " + say.inches(one.less_in) + " less at " + names[pick]
        : "With a limit of " + say.duration(one.limit_min) + (i === home ? ", as now" : "");
    answer.replaceChildren(
      h("p", null, change),
      h("p", { className: "sign" }, one.pick ? names[one.pick] : (say.NO_PICK[one.reason] ?? ["No pick"])[0]),
    );
    parts.forEach((p, k) => bars[k].classList.toggle("now", i >= p.from && i <= p.to));
    use.hidden = mode === "snow" || i === home;
    use.onclick = () => change2(one.limit_min);
  };
  const change2 = (limit) => change(() => (state.starts[0].limit_min = limit));
  const slider = h("input", {
    type: "range",
    min: 0,
    max: list.length - 1,
    step: 1,
    value: home,
    "aria-label": mode === "snow" ? "Less snow at the pick, in inches" : "Your drive limit",
    oninput: (e) => show(Number(e.target.value)),
  });
  slider.value = home;
  show(home);
  const first = parts.find((p) => p.from > 0);
  const button = (key, label) =>
    h(
      "button",
      {
        type: "button",
        "aria-pressed": String(mode === key),
        onclick: () => {
          state.flip = key;
          render();
        },
      },
      label,
    );
  return h(
    "section",
    { className: "flip", "aria-label": "What flips it" },
    h("h2", null, "What flips it"),
    snow && h("div", { className: "switch" }, button("snow", "Less snow there"), button("limit", "Your limit")),
    answer,
    h("div", { className: "track" }, h("div", { className: "parts", "aria-hidden": "true" }, bars), slider),
    h(
      "div",
      { className: "ends" },
      mode === "snow"
        ? [h("span", null, "forecast"), h("span", null, say.inches(list[list.length - 1].less_in) + " less")]
        : [h("span", null, say.duration(list[0].limit_min)), h("span", null, say.duration(list[list.length - 1].limit_min))],
    ),
    mode === "snow" &&
      h(
        "p",
        { className: "soft" },
        first ? "The answer changes with " + say.inches(list[first.from].less_in) + " less snow." : "No amount of missing snow here changes the answer.",
      ),
    use,
  );
}

function everyResort() {
  const { call } = state;
  const rows = dayOf().resorts;
  const rank = call ? Object.fromEntries(call.ranking.map((r) => [r.id, r])) : {};
  const order = call
    ? call.ranking.map((r) => rowOf(r.id))
    : [...rows].sort((a, b) => (b.median_in ?? -1) - (a.median_in ?? -1));
  const top = Math.max(2, ...rows.map((r) => r.median_in ?? 0));
  return h(
    "section",
    { "aria-label": "All resorts" },
    h("h2", null, "All " + rows.length + " resorts"),
    h("p", { className: "soft" }, call ? "In the order of the rule for this day." : "In the order of new snow. This is no pick."),
    h(
      "ul",
      { className: "all numbers" },
      order.map((row) => {
        const r = rank[row.id];
        const line = h("i");
        line.style.width = Math.round(((row.median_in ?? 0) / top) * 72) + "px";
        const own = call?.drives[0];
        const parts = !call
          ? [resortOf(row.id).state === "WA" ? "Washington" : "Oregon"]
          : [
              own.minutes[row.id] === null ? "drive not known" : say.duration(own.minutes[row.id]),
              r.removed ? say.REMOVED[r.removed] : r.backers.length + " of " + r.votes_arrived + " centers",
            ];
        return h(
          "li",
          { className: (r?.removed ? "out" : "") + (call?.pick === row.id ? " is-pick" : "") },
          h(
            "a",
            { href: "#/why/" + row.id },
            h("span", null, h("span", { className: "place" }, names[row.id]), h("span", { className: "sub" }, h("br"), parts.join(", "))),
            h("span", { className: "amount" }, say.inches(row.median_in), line),
          ),
        );
      }),
    ),
  );
}

function startLine() {
  return h(
    "a",
    { className: "second-button", href: "#/starts" },
    state.starts.length === 1 ? "1 start, limit " + say.duration(state.starts[0].limit_min) : state.starts.length + " starts",
  );
}

function callPage() {
  const { call } = state;
  const rows = dayOf().resorts;
  const most = rows.reduce((a, b) => ((b.median_in ?? -1) > (a.median_in ?? -1) ? b : a));
  const row = call?.pick ? rowOf(call.pick) : call?.nearest ? rowOf(call.nearest) : most;
  const resort = resortOf(row.id);
  const line = row.snow_line_ft === null ? "" : " Bold lines are above the snow line, near " + say.feet(row.snow_line_ft) + ".";
  const caption = (call?.pick === row.id ? "" : resort.name + ". ") + "The land from the south." + line;
  let body;
  if (state.problem)
    body = [
      h("h1", { className: "sign name words" }, "No answer"),
      h("p", null, state.problem),
      h("button", { type: "button", className: "second-button", onclick: () => change(() => {}) }, "Try again"),
    ];
  else if (call) body = call.pick ? picked() : noPick();
  else if (state.busy) body = [h("h1", { className: "sign name words" }, "Asking for the drives")];
  else
    body = [
      h("h1", { className: "sign name words" }, "Where do you start?"),
      h("p", null, "Five weather centers vote on 18 resorts. Add a start and a drive limit, and the app makes one call for the day."),
      h("a", { className: "main-button", href: "#/starts" }, "Add a start"),
      NOTICE(),
    ];
  return h(
    "div",
    { className: "first" },
    h("div", { className: "top" }, days()),
    art(resort, row, caption),
    h(
      "div",
      { className: "column" },
      h("div", { className: "call", "aria-busy": String(state.busy) }, body, call && startLine(), call && flip(), everyResort()),
      footer(),
    ),
  );
}

// --- levels 2 to 4 ----------------------------------------------------------------

function levels(now, id, key) {
  const items = [
    ["The Call", "#/"],
    ["The Why", "#/why/" + id],
    ["The Factor", key && "#/factor/" + id + "/" + key],
    ["The Source", null],
  ];
  return h(
    "ol",
    { className: "levels", "aria-label": "Levels" },
    items.map(([label, to], i) =>
      h(
        "li",
        null,
        i < now
          ? h("a", { href: to, className: "past" }, label)
          : h("span", { className: i === now ? "here" : "", "aria-current": i === now ? "step" : null }, label),
      ),
    ),
  );
}

const link = (to, head, text) =>
  h("li", null, h("a", { href: to }, h("span", null, h("span", { className: "sign" }, head), h("p", null, text))));

function whyPage(id) {
  const resort = resortOf(id);
  const { call } = state;
  const { list, against } = say.why(resort, rowOf(id), call, names);
  const to = (x) => "#/factor/" + id + "/" + x.key;
  const second = call?.pick === id ? call.runner_up : call?.pick;
  return h(
    "div",
    { className: "deep" },
    levels(1, id),
    h("h1", null, resort.name),
    h("p", { className: "soft" }, say.longDay(state.day) + (call?.pick === id ? ", the pick" : call ? ", not the pick" : "")),
    zeroNote(id),
    h("p", { className: "label" }, call?.pick === id ? "Three reasons for it" : "Three facts"),
    h("ul", { className: "rows" }, list.map((x) => link(to(x), x.head, x.text))),
    h("p", { className: "label" }, "One against it"),
    h("ul", { className: "rows" }, link(to(against), against.head, against.text)),
    call?.pick && [
      h("p", { className: "label" }, call.pick === id ? "The runner-up" : "The pick"),
      h(
        "ul",
        { className: "rows" },
        second
          ? link("#/why/" + second, names[second], say.inches(rowOf(second).median_in) + " of new snow, your drive: " + say.duration(call.drives[0].minutes[second]))
          : h("li", null, h("div", { className: "row" }, "No other resort can be the pick on this day.")),
      ),
    ],
    h("a", { className: "second-button", href: "#/mountain/" + id }, "Turn the mountain"),
  );
}

const zeroNote = (id) => {
  const text = say.noneOpen(rowOf(id).report, state.data.report_old_after_hours);
  return text && h("p", { className: "none-open" }, h("b", null, text));
};
const newestReport = (id) => say.reportOf(rowOf(id).report, state.data.report_old_after_hours);

// The words on the report: the name of the row, and one line below it.
function reportWords(r) {
  if (r.kind === "link_only") return ["Report: link only", "We do not read the report of this resort. Open its page"];
  if (r.kind === "missing") return ["No report now", "We could not read the report of this resort. Open its page"];
  if (r.kind === "old")
    return ["The report is old", (r.time ? "It is from " + say.clock(r.time) : "It gives no time") + ", so we do not use it. Open its page"];
  const snow = Number.isFinite(r.new_24h_in) ? say.inches(r.new_24h_in) + " of new snow in 24 hours" : "no number for new snow";
  return ["The resort reports " + snow, "Report of " + say.clock(r.time) + ". Open its page"];
}

const OPEN_WORDS = {
  open: ["The resort is open. ", "Its own report says so, and it counts for the next ski day."],
  closed: ["The resort is closed. ", "Its own report says so, so it cannot be the pick for the next ski day."],
  not_known: ["Open status not known. ", "We have no report that tells it for this day, so the confidence is one step lower."],
};

const FACTORS = {
  votes: {
    title: "The spread of the votes",
    body(id) {
      const row = rowOf(id);
      const rank = state.call?.ranking.find((r) => r.id === id);
      const fits = new Set(state.call ? state.call.ranking.filter((r) => !r.removed).map((r) => r.id) : dayOf().resorts.map((r) => r.id));
      const best = Object.fromEntries(
        say.KEYS.map((k) => [k, Math.max(0, ...dayOf().resorts.filter((r) => fits.has(r.id) && r.votes[k]).map((r) => r.votes[k].snow_in))]),
      );
      const top = Math.max(2, ...Object.values(best), ...say.KEYS.map((k) => row.votes[k]?.snow_in ?? 0)) * 1.04;
      return [
        h("p", null, "Each dot is the new snow that one center gives this resort. The line is the best value of the same center at a resort in the limits. A full dot backs this resort. A center with less than " + say.inches(state.data.floor_in) + " at its best resort backs nobody."),
        h(
          "div",
          { className: "spread numbers" },
          say.KEYS.map((k) => {
            const v = row.votes[k];
            const rail = h("span", { className: "rail", "aria-hidden": "true" });
            const mark = h("u");
            mark.style.left = (best[k] / top) * 100 + "%";
            rail.append(mark);
            if (v) {
              const dot = h("i", { className: rank?.backers.includes(k) ? "yes" : "" });
              dot.style.left = (v.snow_in / top) * 100 + "%";
              rail.append(dot);
            }
            return h("a", { href: "#/source/" + id + "/votes" }, h("span", null, say.CENTERS[k]), h("b", null, v ? say.inches(v.snow_in) : "no data"), rail);
          }),
        ),
        h("p", { className: "soft" }, "Median: " + say.inches(row.median_in) + ", at the middle height of " + say.feet(resortOf(id).mid_ft) + "."),
      ];
    },
  },
  weather: {
    title: "Snow line and wind",
    body(id) {
      const row = rowOf(id);
      return [
        heightFigure(resortOf(id), row),
        h("p", null, "Strongest wind of one hour: " + say.wind(row.wind_mph) + ". Mean temperature at the middle height: " + say.degrees(row.temp_f) + "."),
        h("p", { className: "soft" }, "The snow line is our estimate from the temperature. It is the height where half of the water falls as snow."),
      ];
    },
  },
  station: {
    title: "Station against report",
    body(id) {
      const { station, report } = rowOf(id);
      const said = newestReport(id);
      const [title, line] = reportWords(said);
      const [status, reason] = OPEN_WORDS[said.open_status] ?? OPEN_WORDS.not_known;
      return [
        h(
          "ul",
          { className: "rows" },
          link("#/source/" + id + "/station", station ? say.inches(station.snow_in) + " at the station" : "No station value", station ? "Measured in the 24 hours to " + say.clock(station.time) : "This resort has no snow station near it, or it gave no value"),
          h(
            "li",
            null,
            h(
              "a",
              { href: report.url, target: "_blank", rel: "noopener noreferrer" },
              h("span", null, h("span", { className: "sign" }, title), h("p", null, line)),
            ),
          ),
        ),
        zeroNote(id),
        h("p", null, h("b", null, status), reason),
        h("p", { className: "soft" }, "The station tells about the past day, and not about the forecast."),
      ];
    },
  },
  drive: {
    title: "The drive",
    body(id) {
      const { call } = state;
      if (!call) return [h("p", null, "Add a start to see the drive."), h("a", { className: "main-button", href: "#/starts" }, "Add a start")];
      const own = call.drives[0];
      return [
        driveFigure(own.minutes[id], state.starts[0].limit_min),
        groupLine(id),
        h("p", null, h("b", null, "Pass status not known. "), "A drive in a storm takes longer. Look at the passes and the chain rules: ", h("a", { href: "https://wsdot.com/travel/real-time/mountainpasses", target: "_blank", rel: "noopener noreferrer" }, "Washington"), ", ", h("a", { href: "https://tripcheck.com", target: "_blank", rel: "noopener noreferrer" }, "Oregon"), "."),
        h("p", { className: "soft" }, "Drives round up to the next 5 minutes, without traffic."),
      ];
    },
  },
};

function heightFigure(resort, row) {
  const low = Math.min(resort.base_ft, row.snow_line_ft ?? resort.base_ft) - 500;
  const high = Math.max(resort.top_ft, Math.min(row.snow_line_ft ?? 0, resort.top_ft + 2000)) + 500;
  const y = (m) => 250 - ((Math.min(high, Math.max(low, m)) - low) / (high - low)) * 220;
  const mark = (name, m) => {
    const amount = say.snowAt(row.snow_by_elevation, m);
    return [
      s("line", { x1: 0, x2: 340, y1: y(m), y2: y(m), stroke: "var(--line)" }),
      s("text", { x: 0, y: y(m) - 6 }, name + ", " + say.feet(m)),
      s("text", { x: 340, y: y(m) - 5, "text-anchor": "end", class: "big" }, amount === null ? "" : say.inches(amount)),
    ];
  };
  const parts = [...mark("Top", resort.top_ft), ...mark("Middle", resort.mid_ft), ...mark("Base", resort.base_ft)];
  if (row.snow_line_ft !== null) {
    const at = y(row.snow_line_ft);
    parts.push(
      s("line", { x1: 0, x2: 340, y1: at, y2: at, stroke: "var(--glow)", "stroke-width": 3 }),
      s("text", { x: 170, y: at + 18, "text-anchor": "middle" }, "Snow line, " + say.feet(row.snow_line_ft)),
    );
  }
  return s("svg", { viewBox: "0 0 340 280", class: "figure", role: "img", "aria-label": "New snow at the top, the middle and the base, with the snow line" }, ...parts);
}

function driveFigure(minutes, limit) {
  const top = Math.max(minutes ?? 0, limit) * 1.05;
  const x = (m) => (m / top) * 340;
  const parts = [
    s("line", { x1: 0, x2: 340, y1: 62, y2: 62, stroke: "var(--line)", "stroke-width": 14 }),
    s("text", { x: 0, y: 40, class: "big" }, "Your drive: " + say.duration(minutes)),
    s("line", { x1: x(limit), x2: x(limit), y1: 48, y2: 78, stroke: "var(--glow)", "stroke-width": 4 }),
    s("text", { x: Math.min(336, x(limit)), y: 98, "text-anchor": "end" }, "Your limit: " + say.duration(limit)),
  ];
  if (minutes !== null) parts.splice(1, 0, s("line", { x1: 0, x2: x(minutes), y1: 62, y2: 62, stroke: "var(--ink)", "stroke-width": 14 }));
  return s("svg", { viewBox: "0 0 340 108", class: "figure", role: "img", "aria-label": "Your drive against your limit" }, ...parts);
}

function factorPage(id, key) {
  return h(
    "div",
    { className: "deep" },
    levels(2, id, key),
    h("p", { className: "soft" }, resortOf(id).name + ", " + say.longDay(state.day)),
    h("h1", null, FACTORS[key].title),
    FACTORS[key].body(id),
    h("ul", { className: "rows" }, link("#/source/" + id + "/" + key, "The source", "The raw value, its time, its age and its link")),
  );
}

const facts = (rows) =>
  h("dl", { className: "source numbers" }, rows.map(([name, value]) => h("div", null, h("dt", null, name), h("dd", null, value))));
const out = (url) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, new URL(url).hostname);
const raw = (v, unit) => (v === null || v === undefined ? "no data" : v + " " + unit);

const SOURCES = {
  votes: (id) =>
    say.KEYS.map((k) => {
      const v = rowOf(id).votes[k];
      return [
        h("h3", null, say.CENTERS[k]),
        v
          ? facts([["Value", say.inches(v.snow_in)], ["Model", v.model], ["Model run", say.runOf(v)], ...(v.source_time_basis === "run_before" ? [["Note", "The value comes from the run before. The newest run does not reach this day"]] : []), ["Our read", say.ago(v.read_at) + ", " + say.clock(v.read_at)], ["Link", out(v.url)]])
          : h("p", { className: "source soft" }, "No value for this day. A missing value is never 0."),
      ];
    }),
  weather: (id) => {
    const row = rowOf(id);
    return [
      facts([
        ["Temperature", say.degrees(row.temp_f) + ", median of the centers"],
        ["Wind", say.wind(row.wind_mph) + ", median of the centers"],
        ["Snow line", say.feet(row.snow_line_ft) + ", our estimate"],
        ["Heights", "base " + say.feet(resortOf(id).base_ft) + ", middle " + say.feet(resortOf(id).mid_ft) + ", top " + say.feet(resortOf(id).top_ft)],
        ["Read", say.clock(state.data.run_at)],
        ["Age", say.ago(state.data.run_at)],
        ["Link", out("https://open-meteo.com/en/docs")],
      ]),
    ];
  },
  station: (id) => {
    const { station, report } = rowOf(id);
    const said = newestReport(id);
    return [
      station
        ? facts([["Value", say.inches(station.snow_in)], ["Measured to", say.clock(station.time)], ["Age", say.ago(station.time)], ["Link", out(station.url)]])
        : h("p", null, "No station value. A missing value is never 0."),
      h("h3", null, "Report of the resort"),
      said.kind === "read"
        ? facts([
            ["New snow, 24 hours", say.inches(said.new_24h_in)],
            ["New snow, 48 hours", say.inches(said.new_48h_in)],
            ["New snow, 72 hours", say.inches(said.new_72h_in)],
            ["Base", say.inches(said.base_in)],
            ["Snow at the top", say.inches(said.top_in)],
            ["Open lifts", raw(said.lifts_open, "")],
            ["Open trails", raw(said.trails_open, "")],
            ["Open on this ski day", { open: "yes", closed: "no" }[said.open_status] ?? "not known"],
            ["Report of", say.clock(said.time)],
            ["Age", say.ago(said.time)],
            ["Read", said.read_at ? say.clock(said.read_at) : "not known"],
            ["Link", out(report.url)],
          ])
        : [h("p", null, reportWords(said)[1] + "."), facts([["Link", out(report.url)]])],
    ];
  },
  drive: (id) => [
    facts([
      ["Value", state.call ? raw(state.call.drives[0].minutes[id], "min") : "no start yet"],
      ["Router", "Valhalla, our own, with the date and the hour of the trip"],
      ["Map data", h("a", { href: "https://www.openstreetmap.org/copyright", target: "_blank", rel: "noopener noreferrer" }, "OpenStreetMap contributors")],
      ["Privacy", "The start goes to our router only, for one answer"],
    ]),
  ],
};

function sourcePage(id, key) {
  return h(
    "div",
    { className: "deep" },
    levels(3, id, key),
    h("p", { className: "soft" }, resortOf(id).name + ", " + say.longDay(state.day)),
    h("h1", null, "The source"),
    SOURCES[key](id),
  );
}

// --- the starts ---------------------------------------------------------------

let startMap = null;
function closeStartMap() {
  startMap?.view?.close();
  startMap = null;
}

function addStart(place) {
  if (state.starts.length >= MAX_STARTS) return;
  change(() =>
    state.starts.push({
      name: place.name,
      // Two decimals are about half a mile: enough for a drive, and less than an address.
      lat: Math.round(place.lat * 100) / 100,
      lon: Math.round(place.lon * 100) / 100,
      limit_min: state.starts[0]?.limit_min ?? 180,
    }),
  );
}

function startsPage() {
  const full = state.starts.length >= MAX_STARTS;
  const step = (i, by) =>
    change(() => (state.starts[i].limit_min = Math.min(600, Math.max(15, state.starts[i].limit_min + by))));
  // The map stays open while the list changes, so it keeps its place.
  if (startMap?.dark !== isDark()) closeStartMap();
  startMap?.view?.setStarts(state.starts);
  const mine = startMap ?? {
    dark: isDark(),
    box: h("div", { className: "start-map", role: "application", "aria-label": "Map: tap to add a start" }),
  };
  const { box } = mine;
  if (!full && !startMap) {
    startMap = mine;
    queueMicrotask(async () => {
      try {
        const { openStartMap } = await import("./mountain.js");
        if (startMap !== mine) return;
        mine.view = await openStartMap(box, {
          towns: TOWNS,
          resorts: state.data.resorts,
          dark: isDark(),
          onTown: addStart,
          onPoint: (lat, lon) => {
            if (lat > AREA.south && lat < AREA.north && lon > AREA.west && lon < AREA.east) addStart({ name: "A point on the map", lat, lon });
          },
        });
        if (startMap === mine) mine.view.setStarts(state.starts);
        else mine.view.close();
      } catch {
        box.classList.add("flat");
        box.replaceChildren(h("p", { className: "soft" }, "The map does not work on this phone. Choose a town."));
      }
    });
  }
  return h(
    "div",
    { className: "deep" },
    h("h1", null, "Who drives from where"),
    h("p", { className: "soft" }, "The starts stay in this browser. The server uses them for one answer and keeps nothing. A point on the map is rounded to about half a mile."),
    state.starts.map((x, i) =>
      h(
        "section",
        { className: "start", "aria-label": i ? "Person " + (i + 1) : "You" },
        h(
          "header",
          null,
          h("div", null, h("span", { className: "soft" }, i ? "Person " + (i + 1) : "You"), h("h3", null, x.name)),
          h("button", { type: "button", className: "remove", onclick: () => change(() => state.starts.splice(i, 1)) }, "Remove"),
        ),
        h(
          "div",
          { className: "step numbers" },
          h("button", { type: "button", "aria-label": "15 minutes less", onclick: () => step(i, -15) }, "\u2212"),
          h("div", null, h("div", { className: "sign" }, say.duration(x.limit_min)), h("div", { className: "soft" }, "drive limit, one way")),
          h("button", { type: "button", "aria-label": "15 minutes more", onclick: () => step(i, 15) }, "+"),
        ),
      ),
    ),
    state.starts.length > 0 && h("p", null, h("a", { className: "main-button", href: "#/" }, "See the call")),
    full
      ? h("p", { className: "label" }, "Six starts is the most.")
      : [
          h("p", { className: "label" }, state.starts.length ? "Add another person" : "Choose a town"),
          h("div", { className: "towns" }, TOWNS.map((t) => h("button", { type: "button", onclick: () => addStart(t) }, t.name))),
          h("p", { className: "label" }, "Or tap on the map"),
          box,
        ],
  );
}

// --- the mountain ---------------------------------------------------------------

let mountain;
function mountainPage(id) {
  const resort = resortOf(id);
  const row = rowOf(id);
  const looking = h("p", { className: "looking", role: "status" }, "Reading the land");
  const land = h("div", { className: "land" });
  const tool = (name, label, act) => h("button", { type: "button", "aria-label": label, onclick: act }, icon(...ICONS[name]));
  const pad = h(
    "div",
    { className: "pad" },
    tool("left", "Turn left", () => mountain?.turn(-45)),
    tool("right", "Turn right", () => mountain?.turn(45)),
    tool("up", "Tilt", () => mountain?.tilt(mountain.map.getPitch() > 60 ? -60 : 25)),
  );
  queueMicrotask(async () => {
    try {
      const { openMountain } = await import("./mountain.js");
      if (!land.isConnected) return;
      const open = await openMountain(land, {
        resort,
        table: row.snow_by_elevation,
        dark: isDark(),
        onTurn: (side) => (looking.textContent = "You look at the " + side + " side"),
        onReady: () => (land.dataset.ready = "yes"),
      });
      if (land.isConnected) mountain = open;
      else open.close();
    } catch {
      const canvas = h("canvas", { role: "img", "aria-label": "The land around " + resort.name });
      land.classList.add("flat");
      land.replaceChildren(canvas);
      new Ridge(canvas).show(resort, say.tileHeight(row.snow_line_ft));
      looking.textContent = "The 3D view does not work on this phone. This is the south side.";
      pad.remove();
    }
  });
  const table = row.snow_by_elevation;
  const steps = [0, 2, 4, 8, 12];
  return h(
    "div",
    { className: "mountain" },
    h("div", { className: "stage" }, land, h("div", { className: "over" }, looking), pad),
    h(
      "div",
      { className: "beside" },
      h("h1", null, "Turn the mountain"),
      h(
        "label",
        { className: "pick-resort" },
        h("span", { className: "soft" }, "Resort"),
        (() => {
          const list = h("select", { onchange: (e) => (location.hash = "#/mountain/" + e.target.value) }, state.data.resorts.map((r) => h("option", { value: r.id }, r.name)));
          list.value = id;
          return list;
        })(),
      ),
      h("p", null, "New snow by height, " + say.longDay(state.day)),
      table
        ? [
            h(
              "div",
              { className: "legend", "aria-label": "Whiter land has more new snow" },
              steps.map((v) => {
                const chip = h("i");
                const mix = (a, b) => Math.round(a + (b - a) * say.whiteness(v));
                const [low, high] = isDark() ? [[46, 64, 84], [226, 238, 248]] : [[128, 143, 158], [255, 255, 255]];
                chip.style.background = "rgb(" + low.map((c, i) => mix(c, high[i])).join(",") + ")";
                return chip;
              }),
              steps.map((v) => h("span", null, v === 12 ? "12 in +" : v + " in")),
            ),
            h(
              "table",
              { className: "heights numbers" },
              h("tbody", null, [["Top", resort.top_ft], ["Middle", resort.mid_ft], ["Base", resort.base_ft]].map(([name, m]) => h("tr", null, h("th", { scope: "row" }, name + ", " + say.feet(m)), h("td", null, say.inches(say.snowAt(table, m)))))),
            ),
            h("p", { className: "key-text soft" }, "Our estimate, from the median and the temperature at the middle height. Wind moves snow, and this view does not know it."),
          ]
        : h("p", null, h("b", null, "No data for new snow by height. "), "The forecast for the middle height is missing, or it is too warm to tell."),
      h("p", { className: "soft" }, "One finger turns and tilts. Two fingers zoom. Heights are drawn 1.2 times as high."),
      footer(),
    ),
  );
}

// --- the rest ------------------------------------------------------------------

const readLine = () => "The last read was " + say.ago(state.data.run_at) + ", " + say.clock(state.data.run_at) + ".";

const oldNote = () =>
  h("p", { className: "old", role: "status" }, h("b", null, "These forecasts are old. "), readLine() + " New snow and wind can be different now.");

/** This page has no ratings, and says so when the server has some. No field: it has none. */
const onlyNew = () =>
  "avalanche_state" in state.data && state.data.avalanche_state !== "off"
    ? [h("p", { className: "old" }, "Avalanche warnings are only on the new page. ", h("a", { href: "/next/" }, "Open the new page"))]
    : [];

function tooOldPage() {
  const [head, more] = say.NO_PICK.forecasts_too_old;
  return h("div", { className: "deep" }, h("h1", null, head), h("p", null, readLine()), h("p", null, more));
}

function backcountryPage() {
  return h(
    "div",
    { className: "deep" },
    h("h1", null, "Backcountry comes later"),
    h("p", null, "This part comes after the resort part. It has no places, no danger and no ranking today, and nothing in this app says that a place outside a resort is safe."),
    h("p", null, "The resort pick says nothing about the land outside the ropes."),
  );
}

function footer() {
  const { run_at: at } = state.data;
  return h(
    "footer",
    null,
    h("p", null, "Forecast read " + say.ago(at) + ", " + say.clock(at) + "."),
    h(
      "details",
      null,
      h("summary", null, "Sources and credits"),
      h("p", null, "Forecasts: Open-Meteo.com, CC BY 4.0, changed by us to snow and medians. Stations: USDA NRCS SNOTEL. Drives: Valhalla with map data of OpenStreetMap contributors, ODbL."),
      h("p", null, "Land: Terrain Tiles on AWS Open Data. United States 3DEP, GMTED2010 and SRTM data courtesy of the U.S. Geological Survey. ETOPO1: U.S. National Oceanic and Atmospheric Administration. Canada: contains information licensed under the Open Government Licence, Canada."),
      h("p", null, "Map library: MapLibre GL JS, BSD 3-Clause. Fonts: Barlow Condensed and Atkinson Hyperlegible Next, SIL Open Font License."),
    ),
  );
}

function bar() {
  $("bar").replaceChildren(
    h("a", { className: "sign", href: "#/" }, "Ski planner"),
    h("span", { className: "test" }, "Test version"),
    h(
      "button",
      {
        type: "button",
        className: "icon-button",
        "aria-label": "Light or dark",
        onclick: () => {
          theme(isDark() ? "light" : "dark");
          memory.set("theme", isDark() ? "dark" : "light");
          render();
        },
      },
      icon(...ICONS.theme),
    ),
  );
}

function tabs(now) {
  const items = [
    ["resorts", "Resorts", "#/"],
    ["mountain", "Mountain", "#/mountain"],
    ["back", "Backcountry", "#/backcountry"],
  ];
  $("tabs").replaceChildren(
    ...items.map(([key, label, to]) => h("a", { href: to, "aria-current": key === now ? "page" : null }, icon(...ICONS[key]), label)),
  );
}

const theme = (name) => (document.documentElement.dataset.theme = name);

function route() {
  const [page = "", id, key] = location.hash.replace(/^#\/?/, "").split("/");
  const known = state.data.resorts.some((r) => r.id === id);
  if (page === "why" && known) return ["resorts", whyPage(id)];
  if (page === "factor" && known && FACTORS[key]) return ["resorts", factorPage(id, key)];
  if (page === "source" && known && SOURCES[key]) return ["resorts", sourcePage(id, key)];
  if (page === "mountain") {
    const other = state.call?.pick ?? state.data.resorts[0].id;
    return ["mountain", mountainPage(known ? id : other)];
  }
  if (page === "backcountry") return ["back", backcountryPage()];
  if (page === "starts") return ["resorts", startsPage()];
  return ["resorts", callPage()];
}

function render() {
  if (!state.data) return;
  mountain?.close();
  mountain = undefined;
  if (!location.hash.startsWith("#/starts") || state.starts.length >= MAX_STARTS) closeStartMap();
  bar();
  if (!state.data.days.length) {
    tabs("resorts");
    $("page").replaceChildren(...onlyNew(), h("div", { className: "deep" }, h("h1", null, "No forecast yet"), h("p", null, "No weather center gave a value.")));
    return;
  }
  const strip = document.querySelector(".days")?.scrollLeft;
  const age = say.freshness(state.data);
  // An old file is no base for a place to go: only this text stays.
  const [tab, page] = age === "too_old" && !location.hash.startsWith("#/backcountry") ? ["resorts", tooOldPage()] : route();
  tabs(tab);
  $("page").replaceChildren(...onlyNew(), ...(age === "old" ? [oldNote()] : []), page);
  if (strip) document.querySelector(".days")?.scrollTo({ left: strip });
}

let lastRead = 0;
async function read() {
  const answer = await fetch("/api/results");
  if (!answer.ok) throw new Error("no results");
  state.data = await answer.json();
  lastRead = Date.now();
  for (const r of state.data.resorts) names[r.id] = r.name;
  if (!dayOf()) state.day = state.data.days[0]?.date ?? null;
}

async function start() {
  theme(memory.get("theme", matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  bar();
  try {
    await read();
  } catch {
    $("page").replaceChildren(
      h("div", { className: "deep" }, h("h1", null, "No forecast yet"), h("p", null, "The first read is not complete, or the server is not there. Try again in a few minutes.")),
    );
    return;
  }
  // A phone can keep the page open for days, so it reads again when it wakes.
  addEventListener("visibilitychange", async () => {
    if (document.hidden || Date.now() - lastRead < READ_AGAIN_MS) return;
    try {
      const before = state.data.run_at;
      await read();
      if (state.data.run_at !== before) await ask();
    } catch {
      // The file of before stays, and its age is on the page.
    }
    render();
  });
  addEventListener("hashchange", () => {
    render();
    scrollTo(0, 0);
    $("page").focus({ preventScroll: true });
  });
  await ask();
  render();
}
start();
