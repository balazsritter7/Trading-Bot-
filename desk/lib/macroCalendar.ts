export type MacroEventKind = "FOMC" | "CPI" | "NFP";

export type MacroCalendarEvent = {
  id: string;
  kind: MacroEventKind;
  title: string;
  releaseAtUtc: string;
  impact: "Magas";
  note: string;
};

const NOTES: Record<MacroEventKind, string> = {
  FOMC: "A Fed kamatdöntése után gyakran megugrik a volatilitás, mert a piac azonnal árazza a következő kamatutat.",
  CPI: "Az inflációs adat meglepetése gyorsan mozgatja a kötvényeket, a dollárt és a kockázatos eszközöket.",
  NFP: "A munkaerőpiaci jelentés a Fed következő lépésére utal, ezért a megjelenés körül sűrűn változnak az árak.",
};

const TITLES: Record<MacroEventKind, string> = {
  FOMC: "Fed kamatdöntés",
  CPI: "US CPI infláció",
  NFP: "US NFP munkaerőpiac",
};

/** Official 2027 FOMC decision days. Statement time is 14:00 America/New_York. */
const FOMC_2027 = [
  "2027-01-27",
  "2027-03-17",
  "2027-04-28",
  "2027-06-09",
  "2027-07-28",
  "2027-09-15",
  "2027-10-27",
  "2027-11-17",
];

/** Official BLS CPI release dates for 2027, 08:30 America/New_York. */
const CPI_2027 = [
  "2027-01-13",
  "2027-02-11",
  "2027-03-10",
  "2027-04-13",
  "2027-05-12",
  "2027-06-10",
  "2027-07-14",
  "2027-08-11",
  "2027-09-14",
  "2027-10-14",
  "2027-11-10",
  "2027-12-10",
];

/** Official BLS Employment Situation release dates for 2027, 08:30 America/New_York. */
const NFP_2027 = [
  "2027-01-08",
  "2027-02-05",
  "2027-03-05",
  "2027-04-02",
  "2027-05-07",
  "2027-06-04",
  "2027-07-02",
  "2027-08-06",
  "2027-09-03",
  "2027-10-08",
  "2027-11-05",
  "2027-12-03",
];

function zonedLocalToUtc(date: string, time: string, timeZone: string): Date {
  const [year, month, day] = date.split("-").map(Number);
  const [hour, minute] = time.split(":").map(Number);
  let utc = Date.UTC(year, month - 1, day, hour, minute, 0);
  for (let i = 0; i < 4; i += 1) {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(utc));
    const read = (type: string) => Number(parts.find((part) => part.type === type)?.value ?? "0");
    const asUtc = Date.UTC(read("year"), read("month") - 1, read("day"), read("hour"), read("minute"), read("second"));
    const wanted = Date.UTC(year, month - 1, day, hour, minute, 0);
    utc += wanted - asUtc;
  }
  return new Date(utc);
}

function buildEvent(kind: MacroEventKind, date: string, time: string): MacroCalendarEvent {
  return {
    id: `${kind}-${date}`,
    kind,
    title: TITLES[kind],
    releaseAtUtc: zonedLocalToUtc(date, time, "America/New_York").toISOString(),
    impact: "Magas",
    note: NOTES[kind],
  };
}

export const MACRO_CALENDAR: MacroCalendarEvent[] = [
  ...FOMC_2027.map((date) => buildEvent("FOMC", date, "14:00")),
  ...CPI_2027.map((date) => buildEvent("CPI", date, "08:30")),
  ...NFP_2027.map((date) => buildEvent("NFP", date, "08:30")),
].sort((a, b) => a.releaseAtUtc.localeCompare(b.releaseAtUtc));

export function upcomingMacroEvents(now = new Date(), limit = 5): MacroCalendarEvent[] {
  return MACRO_CALENDAR.filter((event) => Date.parse(event.releaseAtUtc) >= now.getTime()).slice(0, limit);
}

export function budapestDayKey(iso: string | Date): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Budapest",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(typeof iso === "string" ? new Date(iso) : iso);
}

export function countdownLabel(releaseAtUtc: string, now = new Date()): string {
  const eventDay = budapestDayKey(releaseAtUtc);
  const today = budapestDayKey(now);
  const days = Math.round((Date.parse(`${eventDay}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000);
  if (days <= 0) return "Ma";
  if (days === 1) return "Holnap";
  return `${days} nap múlva`;
}
