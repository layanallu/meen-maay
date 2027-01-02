// Every date on the phone is relative to the moment the page runs.
const MINUTE = 60000;
const day = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());
const said = (date, options) => date.toLocaleDateString("ar-SA-u-ca-gregory-nu-latn", options);

export const daysAhead = (count) => {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() + count);
};

// "day: 27" means the latest 27th that has already passed.
export function moment({ ago, day: monthDay }) {
  if (monthDay === undefined) return new Date(Date.now() - ago * MINUTE);
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth() - (now.getDate() > monthDay ? 0 : 1), monthDay, 9, 12);
}

export const hour = (date) => `${date.getHours() % 12 || 12}:${String(date.getMinutes()).padStart(2, "0")}`;
export const longHour = (date) => `${hour(date)} ${date.getHours() < 12 ? "ص" : "م"}`;

// Today shows the time, then "yesterday", then the weekday, then the date, like any inbox.
export function stamp(date, withTime = false) {
  const passed = Math.round((day(new Date()) - day(date)) / 86400000);
  const label = passed <= 0 ? (withTime ? "اليوم" : hour(date)) : passed === 1 ? "أمس"
    : passed < 7 ? said(date, { weekday: "long" }) : said(date, { day: "numeric", month: "long" });
  return withTime ? `${label}، ${longHour(date)}` : label;
}

export const dayName = (date) => said(date, { weekday: "long", day: "numeric", month: "long" });
export const monthName = (date) => said(date, { month: "long", year: "numeric" });

export const minutesLeft = (count) =>
  count <= 1 ? "دقيقة" : count === 2 ? "دقيقتين" : count <= 10 ? `${count} دقايق` : `${count} دقيقة`;
