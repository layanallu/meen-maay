// The host's page. The server sends counts per day, and the chosen range is added up here.
const AGENTS = { planner: "المخطط", caller: "المتصل", watcher: "المراقب", reviewer: "المراجع", operator: "المنفذ",
  player: "لاعب محاكى", evaluator: "المقيّم", tts: "نطق الصوت", stt: "فهم الصوت", wait: "انتظار اللاعب" };
const OUTCOMES = [["caught", "كشفوا النصاب"], ["trusted_right", "عرفوا الصادق"], ["fooled", "انخدعوا وعطوه اللي يبي", true],
  ["wronged", "ظلموا الصادق", true], ["lucky", "حسبوا النصاب صادق وما عطوه شي", true]];
const LINKS = [["operator", "المتصل يطلب من المنفذ، ويجيه الجواب"], ["phone", "الرسالة تنرسل، والجوال يأكد إنها ظهرت"], ["watcher", "كلام اللاعب يوصل للمراقب، ويقراه"]];
const SHOWN = 8;

const $ = (id) => document.getElementById(id);
const number = (n) => Math.round(n).toLocaleString("en-US");
const share = (part, whole) => (whole ? `${Math.round((part / whole) * 100)}%` : "-");
const dollars = (n) => `\u2066$${n && n < 0.1 ? n.toFixed(4) : n.toFixed(2)}\u2069`; // Kept left to right inside Arabic
const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
const hourName = (hour) => `${hour % 12 || 12} ${hour < 12 ? "ص" : "م"}`;
const shortDay = (day) => `${Number(day.slice(8))}/${Number(day.slice(5, 7))}`;

function make(tag, text = "", className = "") {
  return Object.assign(document.createElement(tag), { textContent: text, className });
}

// --- Parts --------------------------------------------------------------------

function tip(mark, title, rows) {
  const show = () => {
    const box = mark.getBoundingClientRect();
    $("tip").replaceChildren(make("b", title), ...rows.map(([name, value]) => {
      const line = make("div");
      line.append(make("b", value), make("span", ` ${name}`));
      return line;
    }));
    $("tip").hidden = false;
    const { width, height } = $("tip").getBoundingClientRect();
    $("tip").style.left = `${Math.max(8, Math.min(innerWidth - width - 8, box.left + box.width / 2 - width / 2))}px`;
    $("tip").style.top = `${box.top - height - 8 > 0 ? box.top - height - 8 : box.bottom + 8}px`;
  };
  const hide = () => { $("tip").hidden = true; };
  mark.tabIndex = 0;
  mark.setAttribute("aria-label", `${title}: ${rows.map(([name, value]) => `${value} ${name}`).join("، ")}`);
  mark.addEventListener("pointerenter", show);
  mark.addEventListener("focus", show);
  mark.addEventListener("pointerleave", hide);
  mark.addEventListener("blur", hide);
}

// items: { parts: [{ value, wrong }], label, title, rows, out, now }. Only the highest column carries its number.
function columns(into, items, { limit, unit = "" } = {}) {
  const sums = items.map((item) => item.parts.reduce((sum, part) => sum + part.value, 0));
  const top = Math.max(1, limit || 0, ...sums);
  const peak = sums.indexOf(Math.max(...sums));
  into.replaceChildren(...items.map((item, index) => {
    const column = make("div", "", `column${item.out ? " out" : ""}${item.now ? " today" : ""}`);
    if (index === peak && sums[index]) column.append(make("b", `${number(sums[index])}${unit}`));
    for (const part of item.parts) {
      if (!part.value) continue;
      const bar = make("i", "", part.wrong ? "wrong" : "");
      bar.style.height = `max(2px, ${(part.value / top) * 145}px)`;
      column.append(bar);
    }
    if (item.label) column.append(make("span", item.label));
    tip(column, item.title, item.rows);
    return column;
  }));
  if (!limit) return;
  const line = make("div", "", "limit");
  line.style.bottom = `${(limit / top) * 145}px`;
  line.append(make("span", `الحد ${number(limit)}`));
  into.append(line);
}

// rows: { name, note, value, extra, part, wrong }. part is the filled share of the track, from 0 to 1.
function bars(into, rows) {
  into.replaceChildren(...rows.map(({ name, note, value, extra, part, wrong }) => {
    const row = make("div", "", "bar");
    const title = make("p", name);
    if (note) title.append(make("br"), make("small", note));
    const figure = make("b", value);
    if (extra) figure.append(make("small", extra));
    const track = make("div", "", "track");
    const fill = make("i", "", wrong ? "wrong" : "");
    fill.style.width = `${Math.min(1, part || 0) * 100}%`;
    track.append(fill);
    row.append(title, figure, track);
    return row;
  }));
  if (!rows.length) into.append(make("p", "ما فيه بيانات للحين.", "nothing"));
}

function split(into, parts) {
  const whole = parts.reduce((sum, part) => sum + part.value, 0);
  into.hidden = !whole;
  into.replaceChildren(...parts.filter((part) => part.value).map((part) => {
    const wide = part.value / whole >= 0.14;
    const block = make("i", wide ? share(part.value, whole) : "", `${part.kind}${wide ? "" : " tiny"}`);
    block.style.flex = part.value;
    tip(block, part.name, [["", `${number(part.value)} (${share(part.value, whole)})`]]);
    return block;
  }));
  return whole;
}

function figures(into, list) {
  into.replaceChildren(...list.map(([value, label, note]) => {
    const box = make("div");
    box.append(make("b", value), make("span", label));
    if (note) box.append(make("small", note));
    return box;
  }));
}

// --- The chosen range ---------------------------------------------------------

const before = (day, count) => new Date(Date.parse(day) - count * 86400000).toISOString().slice(0, 10);

function addUp(days) {
  const sum = {};
  for (const { counts } of days) for (const [name, count] of Object.entries(counts)) sum[name] = (sum[name] || 0) + count;
  return (name) => sum[name] || 0;
}

// The change from the same number of days before, once there is something to compare with
function change(now, then, length) {
  if (!length || !then) return "";
  const percent = Math.round(((now - then) / then) * 100);
  const when = length === 1 ? "أمس" : "المدة اللي قبلها";
  return percent ? `${percent > 0 ? "▲" : "▼"} ${Math.abs(percent)}% عن ${when}` : `مثل ${when}`;
}

let chosenDays = 30;
function draw(data, length) {
  chosenDays = length;
  for (const button of $("ranges").children) button.setAttribute("aria-pressed", String(Number(button.dataset.days) === length));
  const first = length ? before(data.today, length - 1) : "";
  const chosen = data.days.filter(({ day }) => day >= first);
  const sum = addUp(chosen);
  // Only when the page was already open for all of it. Otherwise the change would look huge
  const comparable = length && data.days[0]?.day <= before(data.today, 2 * length - 1);
  const last = addUp(comparable ? data.days.filter(({ day }) => day < first && day >= before(data.today, 2 * length - 1)) : []);
  const judged = sum("right") + sum("wrong");

  figures($("people"), [
    [number(sum("visitors")), "زائر جديد", change(sum("visitors"), last("visitors"), length)],
    [number(sum("tried")), "جربوا مكالمة", sum("visitors") ? `${share(sum("tried"), sum("visitors"))} من الزوار` : ""],
    [number(sum("calls")), "مكالمة", change(sum("calls"), last("calls"), length)],
    [number(sum("seconds") / 60), "دقيقة كلام", sum("done") ? `المتوسط ${clock(sum("seconds") / sum("done"))}` : ""],
    [number(sum("turned")), "بغوا مكالمة وخلصت الدقايق", sum("turned:player") ? `${number(sum("turned:player"))} خلصوا دقايقهم هم` : ""],
    [share(sum("right"), judged), "حكموا صح", judged ? `${number(sum("right"))} من ${number(judged)}` : ""],
  ]);

  const hours = Array.from({ length: 24 }, (_, hour) => {
    const at = (name) => sum(`hour:${String(hour).padStart(2, "0")}:${name}`);
    return { hour, calls: at("calls"), opens: at("opens"), seconds: at("seconds"), wrong: at("wrong"), judged: at("right") + at("wrong") };
  });
  const busiest = hours.reduce((best, hour) => (hour.calls > best.calls ? hour : best));
  const counted = hours.reduce((total, hour) => total + hour.calls, 0);
  $("hours-about").textContent = counted ? `عدد المكالمات في كل ساعة. الذروة ${hourName(busiest.hour)}، وفيها ${share(busiest.calls, counted)} من المكالمات` : "ما فيه مكالمات في هذي المدة.";
  columns($("hours"), hours.map((h) => ({
    parts: [{ value: h.calls }], label: h.hour % 6 ? "" : hourName(h.hour), title: hourName(h.hour),
    rows: [["مكالمة", number(h.calls)], ["من المكالمات", share(h.calls, counted)], ["فتحوا الموقع", number(h.opens)],
      ["دقيقة كلام", number(h.seconds / 60)], ["حكموا غلط", share(h.wrong, h.judged)]],
  })));

  drawMonth(data, first);

  bars($("funnel"), [["visitors", "دخلوا الموقع"], ["tried", "ردوا على مكالمة"]].map(([key, name]) => ({
    name, value: number(sum(key)), extra: key === "visitors" ? "" : share(sum(key), sum("visitors")), part: sum(key) / (sum("visitors") || 1),
  })).concat(sum("calls") ? [{ name: "من المكالمات، كملت إلى الحكم", value: number(sum("done")), extra: share(sum("done"), sum("calls")), part: sum("done") / sum("calls") }] : []));

  $("verdict-about").textContent = judged ? `${number(judged)} حكم: ${share(sum("right"), judged)} صح و${share(sum("wrong"), judged)} غلط` : "ما فيه أحكام في هذي المدة.";
  split($("verdict"), [{ name: "حكموا صح", value: sum("right"), kind: "right" }, { name: "حكموا غلط", value: sum("wrong"), kind: "wrong" }]);
  bars($("outcomes"), judged ? OUTCOMES.map(([key, name, wrong]) => ({
    name, wrong, value: share(sum(`outcome:${key}`), judged), extra: `${number(sum(`outcome:${key}`))} مرة`, part: sum(`outcome:${key}`) / judged })) : []);

  const rated = split($("survey"), [["real", "إيه"], ["almost", "شوي"], ["fake", "لا"]].map(([kind, name]) => ({ name, kind, value: sum(`rating:${kind}`) })));
  $("survey-key").hidden = !rated;
  $("survey-about").textContent = rated ? `جاوب ${number(rated)} من ${number(judged)} (${share(rated, judged)})` : "ما جاوب أحد في هذي المدة.";

  drawStories(data, sum, false);
  drawText(chosen, sum, data.live);
  drawLinks(sum);
}

// Everything but the voice: the planner, the watcher, the operator and the reviewer, each on whichever model answered
function drawText(chosen, sum, live) {
  const agents = {};
  const models = {};
  for (const { counts } of chosen) {
    for (const [name, count] of Object.entries(counts)) {
      const [, what, agent, model] = name.match(/^text:(\w+):(\w+):(.+)$/) || [];
      if (!what) continue;
      for (const use of [agents[agent] ||= {}, models[model] ||= {}]) use[what] = (use[what] || 0) + count;
    }
  }
  const all = (what) => Object.values(agents).reduce((total, use) => total + (use[what] || 0), 0);
  const size = (use) => (use.in || 0) + (use.out || 0);
  const tokens = all("in") + all("out");
  const voice = chosen.reduce((total, day) => total + day.used, 0) * live.price;
  const spent = voice + all("cost");
  const rows = (group, names = {}) => Object.entries(group).sort(([, a], [, b]) => size(b) - size(a)).map(([key, use]) => ({
    name: names[key] || key, value: share(size(use), tokens), part: size(use) / (tokens || 1),
    extra: `${number(size(use))} توكن`, note: `${number(use.requests || 0)} طلب، ${use.unpriced ? "بدون سعر معروف" : `بـ ${dollars(use.cost || 0)}`}`,
  }));
  $("text-about").textContent = tokens ? `كل اللي يشتغل ورا المكالمة غير الصوت. التكلفة بالسعر المعلن، والخطة المجانية ما تدفع منها شي.${all("unpriced") ? " فيه نموذج ما نعرف سعره، فالمجموع أقل من الحقيقي." : ""}`
    : "ما انصرفت توكنز في هذي المدة.";
  figures($("text"), [
    [number(tokens), "توكن", tokens ? `${share(all("in"), tokens)} قراءة و${share(all("out"), tokens)} كتابة` : ""],
    [sum("calls") ? number(tokens / sum("calls")) : "-", "توكن للمكالمة، المتوسط"],
    [dollars(all("cost")), "تكلفة التوكنز", spent ? `${share(all("cost"), spent)} من المصروف` : ""],
    [dollars(voice), "تكلفة الصوت", spent ? `${share(voice, spent)} من المصروف` : ""],
    [dollars(spent), "المجموع"],
  ]);
  bars($("text-agents"), rows(agents, AGENTS));
  bars($("text-models"), rows(models));
}

// The hand-offs of live calls. Each one is counted when it ends, late and failed ones too
function drawLinks(sum) {
  const rows = LINKS.map(([key, name]) => {
    const [ok, late, failed] = ["ok", "late", "failed"].map((how) => sum(`link:${key}:${how}`));
    return { name, ok, late, failed, all: ok + late + failed, seconds: sum(`link:${key}:seconds`) };
  }).filter((link) => link.all);
  const [all, ok] = ["all", "ok"].map((what) => rows.reduce((total, link) => total + link[what], 0));
  const exact = (part, whole) => (part === whole ? "100%" : `${(Math.floor((part / whole) * 1000) / 10).toFixed(1)}%`); // Never rounded up to 100
  $("links-about").textContent = all ? `${number(ok)} من ${number(all)} مرة وصلت بوقتها (${exact(ok, all)}). واللي تأخر أو فشل معدود هنا بعد.` : "ما فيه مكالمات حية في هذي المدة.";
  bars($("links"), rows.map((link) => ({
    name: link.name, value: exact(link.ok, link.all), part: link.ok / link.all,
    extra: `${number(link.ok)} من ${number(link.all)}`, note: `المتوسط ${(link.seconds / link.all).toFixed(1)} ث، تأخر ${number(link.late)}، فشل ${number(link.failed)}`,
  })));
}

function drawMonth(data, first) {
  const known = new Map(data.days.map((day) => [day.day, day]));
  const days = Array.from({ length: 30 }, (_, back) => before(data.today, 29 - back))
    .map((day) => known.get(day) || { day, counts: {}, used: 0, limit: data.live.day });
  const get = (day, name) => day.counts[name] || 0;
  const label = (day, index) => ({ label: day.day === data.today ? "اليوم" : index % 7 === 1 && index < 27 ? shortDay(day.day) : "", now: day.day === data.today, out: day.day < first });
  const active = days.filter((day) => get(day, "calls"));
  const best = active.reduce((top, day) => (get(day, "calls") > get(top, "calls") ? day : top), days[0]);
  $("month-about").textContent = active.length
    ? `الأحكام في آخر 30 يوم. أنشط يوم ${shortDay(best.day)}، وفيه ${number(get(best, "calls"))} مكالمة. المدة اللي اخترتها لونها أوضح` : "ما فيه مكالمات في آخر 30 يوم.";
  columns($("month"), days.map((day, index) => ({
    ...label(day, index), parts: [{ value: get(day, "wrong"), wrong: true }, { value: get(day, "right") }], title: shortDay(day.day),
    rows: [["زائر جديد", number(get(day, "visitors"))], ["مكالمة", number(get(day, "calls"))], ["حكموا صح", `${number(get(day, "right"))} (${share(get(day, "right"), get(day, "right") + get(day, "wrong"))})`],
      ["حكموا غلط", number(get(day, "wrong"))], ["دقيقة كلام", number(get(day, "seconds") / 60)]],
  })));

  const total = (day, kind) => Object.entries(day.counts).reduce((sum, [name, count]) => sum + (kind.test(name) ? count : 0), 0);
  const cost = (day) => total(day, /^text:cost:/);
  columns($("text-days"), days.map((day, index) => ({
    ...label(day, index), out: false, parts: [{ value: total(day, /^text:(in|out):/) }], title: shortDay(day.day),
    rows: [["توكن", number(total(day, /^text:(in|out):/))], ["تكلفتها", dollars(cost(day))], ["تكلفة الصوت", dollars(day.used * data.live.price)]],
  })));

  const { live } = data;
  const text = data.days.reduce((sum, day) => sum + cost(day), 0);
  const spent = days.reduce((total, day) => total + day.used, 0);
  $("minutes-about").textContent = spent ? `${number(spent)} دقيقة في آخر 30 يوم، والخط المتقطع حد اليوم` : "ما انصرفت دقايق صوت للحين.";
  columns($("minutes"), days.map((day, index) => ({
    ...label(day, index), out: false, parts: [{ value: day.used }], title: shortDay(day.day),
    rows: [["دقيقة صوت", number(day.used)], [`من حد ${number(day.limit)}`, share(day.used, day.limit)]],
  })), { limit: live.day });
  $("money-about").textContent = live.on ? `الحين: ${live.talking} يتكلمون و${live.waiting} ينتظرون، من ${live.lines} خطوط` : "المكالمة الحية مطفية.";
  bars($("money"), [
    ...(live.budget ? [{ name: "من الميزانية كلها، صوت وتوكنز", value: share(live.allSpent, live.budget), extra: `${dollars(live.allSpent)} من ${dollars(live.budget)}`, part: live.allSpent / live.budget }] : []),
    { name: "من رصيد الدقايق كله", value: share(live.used, live.total), extra: `${number(live.used)} من ${number(live.total)} دقيقة`, part: live.used / live.total },
    { name: "من دقايق اليوم", value: share(live.usedToday, live.day), extra: `${number(live.usedToday)} من ${number(live.day)} دقيقة`, part: live.usedToday / live.day },
    { name: "صرفت على الصوت", value: dollars(live.spent), extra: `من $${(live.total * live.price).toFixed(2)}`, part: live.used / live.total },
    { name: "صرفت على توكنز باقي النماذج", value: dollars(text), extra: `${share(text, text + live.spent)} من المصروف كله`, part: text / (text + live.spent || 1) },
  ]);
}

function drawStories(data, sum, all) {
  const played = Object.entries(data.stories).map(([id, story]) => {
    const wrong = sum(`story:${id}:wrong`);
    return { ...story, wrong, fooled: sum(`story:${id}:fooled`), count: wrong + sum(`story:${id}:right`) };
  }).filter((story) => story.count);
  // One player who fell for a story proves little, so a story played more comes first among equals
  played.sort((a, b) => b.wrong / (b.count + 2) - a.wrong / (a.count + 2) || b.count - a.count);
  bars($("stories"), (all ? played : played.slice(0, SHOWN)).map((story) => ({
    name: `${story.org} (${story.legit ? "صادق" : "نصاب"})`, note: story.goal, wrong: true,
    value: share(story.wrong, story.count), extra: `${number(story.wrong)} من ${number(story.count)}`, part: story.wrong / story.count,
  })));
  $("more").hidden = all || played.length <= SHOWN;
  $("more").textContent = `اعرض باقي القصص (${played.length - SHOWN})`;
  $("more").onclick = () => drawStories(data, sum, true);
}

// --- Technical numbers --------------------------------------------------------

function list(title, rows) {
  const section = make("section");
  const into = make("div", "", "bars");
  const top = Math.max(1, ...rows.map((row) => row.size));
  bars(into, rows.map((row) => ({ ...row, part: row.size / top })));
  section.append(make("h2", title), into);
  $("lists").append(section);
}

function drawTechnical(data) {
  const second = (ms) => `${(ms / 1000).toFixed(1)} ث`;
  const counts = (rows) => rows.map(([name, count]) => ({ name, value: number(count), size: count }));
  const { wait } = data.speed;
  figures($("top"), [
    [data.dayLimit ? `${data.today} من ${data.dayLimit}` : data.today, "مكالمات اليوم"],
    [data.voicedLimit ? `${data.voicedToday} من ${data.voicedLimit}` : data.voicedToday, "منها بالصوت السعودي"],
    [wait ? second(wait.median) : "-", "انتظار الرد، الوسيط"],
  ]);
  list("سرعة الرد", Object.entries(data.speed).map(([key, speed]) => ({ name: AGENTS[key] || key, value: second(speed.median), extra: `أبطأ 5%: ${second(speed.p95)}`, size: speed.median })));
  list("استهلاك التوكنز", Object.entries(data.tokens).map(([key, use]) => ({ name: AGENTS[key] || key, value: number(use.input + use.output), extra: `${number(use.requests)} طلب`, size: use.input + use.output })));
  list("النماذج", counts(data.models));
  list("أدوات MCP", counts(data.tools));
  list("الحماية", counts(data.blocks));
  list("الأخطاء", counts(data.errors));
}

// --- Limits ------------------------------------------------------------------

function about(live) {
  const left = Math.max(0, live.total - live.used);
  return `باقي ${number(left)} دقيقة، يعني حوالي ${number(left / 3)} مكالمة من 3 دقايق. ودقايق اليوم تكفي حوالي ${number(live.day / 3)}.`;
}

function limitsForm(data) {
  const form = $("limits");
  const fill = ({ budget, normalDay, player, bigDay, bigMinutes }) => {
    Object.entries({ budget, day: normalDay, player, bigDay, bigMinutes }).forEach(([name, value]) => { form.elements[name].value = value; });
  };
  fill(data.live);
  $("limits-said").textContent = about(data.live);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const { bigDay, ...numbers } = Object.fromEntries(new FormData(form));
    const body = JSON.stringify({ bigDay, ...Object.fromEntries(Object.entries(numbers).map(([name, value]) => [name, Number(value)])) });
    const response = await fetch("/api/limits", { method: "POST", headers: { ...headers, "content-type": "application/json" }, body }).catch(() => null);
    if (!response?.ok) {
      $("limits-said").textContent = "ما انحفظت. تأكد من الأرقام والنت، وجرب مرة ثانية.";
      return;
    }
    data.live = await response.json();
    draw(data, chosenDays);
    $("limits-said").textContent = `انحفظت. ${about(data.live)}`;
  });
}

const headers = { "x-admin-key": location.hash.slice(1) };
const [technical, players] = await Promise.all(["/api/metrics", "/api/insights"].map((path) => fetch(path, { headers })));
if (!technical.ok || !players.ok) $("closed").hidden = false;
else {
  $("open").hidden = $("ranges").hidden = false;
  try { localStorage.setItem("host", "1"); } catch { /* private mode */ }
  const data = await players.json();
  for (const button of $("ranges").children) button.addEventListener("click", () => draw(data, Number(button.dataset.days)));
  draw(data, 30);
  limitsForm(data);
  drawTechnical(await technical.json());
}
