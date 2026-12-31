// The agents, live: who is working, what each one read, and where the data went next.
import { button, el } from "./kit.js";

const NODES = {
  player: {
    x: 300,
    y: 50,
    name: "اللاعب",
    job: "أنت. كل شي يبدأ من ردك.",
    reads: "كلام المتصل ورسايل الجوال",
    gives: "رد صوتي أو مكتوب، وحكم آخر المكالمة",
  },
  voice: {
    x: 180,
    y: 50,
    name: "الصوت",
    job: "يحول كلامك لنص، ورد المتصل لصوت سعودي.",
    reads: "التسجيل، بدون ما يحفظه",
    gives: "نص مع نسبة وضوح، أو ملف صوت",
    tech: "Whisper وOrpheus من Groq",
  },
  guard: {
    x: 60,
    y: 50,
    name: "الحماية",
    job: "كود ثابت يفحص الداخل والطالع. ما يعتمد على نموذج.",
    reads: "كل رد قبل ما يوصل أحد",
    gives: "نص نظيف: الأرقام الحقيقية محجوبة، والتلاعب ممنوع",
    tech: "Guardrails",
  },
  planner: {
    x: 300,
    y: 164,
    name: "المخطط",
    job: "يختار مين يتصل عليك، ويرسم له خطة مرنة.",
    reads: "سجل مكالماتك ونقطة ضعفك",
    gives: "سيناريو وأسلوب وخطة",
    tech: "Plan-and-Execute",
  },
  caller: {
    x: 180,
    y: 164,
    name: "المتصل",
    job: "الشخص اللي تكلمه. يرتجل كل رد.",
    reads: "الخطة، الذاكرة، وملاحظة المراقب",
    gives: "الجملة الجاية",
    tech: "عنده نموذج بديل إذا تأخر الأول",
  },
  watcher: {
    x: 60,
    y: 164,
    name: "المراقب",
    job: "يقرأ ردة فعلك وهو ساكت، وبعدها يكتب التقرير.",
    reads: "آخر ردودك ومكتبة التوعية",
    gives: "حالتك، وش ينحفظ، وتقرير المكالمة",
    tech: "يشتغل بالتوازي مع المتصل",
  },
  memory: {
    x: 60,
    y: 392,
    name: "الذاكرة",
    job: "أشياء انقالت ولا لازم تنسى أو تتناقض.",
    reads: "ملاحظات المراقب",
    gives: "حقايق المكالمة للمتصل",
    tech: "LangGraph state وSQLite",
  },
  models: {
    x: 300,
    y: 392,
    name: "النماذج",
    job: "النماذج اللي تفكر. إذا وقع واحد، اللي بعده يكمل.",
    reads: "طلب من وكيل",
    gives: "رد، مع عدد التوكنز",
    tech: "Gemini ثم DeepSeek ثم Qwen",
  },
  operator: {
    x: 180,
    y: 278,
    name: "المنفذ",
    job: "إذا المتصل وعد برسالة، هو اللي يرسلها.",
    reads: "آخر جملة للمتصل",
    gives: "رسالة توصل جوالك",
    tech: "ReAct",
  },
  tools: {
    x: 180,
    y: 392,
    name: "أدوات MCP",
    job: "الأدوات. كل وكيل مسموح له باللي يخصه بس.",
    reads: "طلب من وكيل مصرح له",
    gives: "سجل اللاعب، الدروس، أو إرسال رسالة",
    tech: "MCP server",
  },
  reviewer: {
    x: 60,
    y: 278,
    name: "المراجع",
    job: "يدقق التقرير. إذا فيه غلط، يرجعه ينكتب من جديد.",
    reads: "التقرير والمكالمة",
    gives: "اعتماد أو رفض مع السبب",
    tech: "Reflexion",
  },
};
// Four rows, read from top to bottom. Only the main flow is drawn; every other route lights up when used.
const LANES = ["كلامك يدخل", "المكالمة", "التنفيذ والتدقيق", "مصادر يسحبون منها"];
const PATHS = [
  ["player", "voice"],
  ["voice", "guard"],
  ["guard", "caller"],
  ["guard", "watcher"],
  ["planner", "caller"],
  ["watcher", "caller"],
  ["caller", "operator"],
  ["watcher", "reviewer"],
  ["operator", "tools"],
];
const OUTCOMES = {
  caught: "كشفته",
  lucky: "سلمت بالحظ",
  fooled: "انخدعت",
  wronged: "ظلمت صادق",
  trusted_right: "حكمك صح",
};
const RULES = {
  knows_the_code: "قال رمز ما يعرفه",
  early_goodbye: "ودّع بدري",
  asks_in_goodbye: "طلب وهو يودع",
  formal: "كلامه رسمي",
  role_break: "طلع من الشخصية",
  repeated: "كرر نفسه",
  question_in_goodbye: "سؤال في الوداع",
  real_institution: "ذكر جهة حقيقية",
  link: "فيه رابط",
  too_long: "طويل",
};
const ERRORS = {
  "http 401": "المفتاح غلط",
  "http 402": "الرصيد خلص",
  "http 429": "وصلنا الحد",
  "http 404": "اسم النموذج غلط",
  late: "تأخر، فكملنا بدونه",
  ReadTimeout: "تأخر وما رد",
  "empty audio": "الصوت وصل فاضي، نعيده",
};
const secret = "مخفي لين تحكم على المتصل";

const quote = (text = "") => `«${text.length > 90 ? `${text.slice(0, 90)}...` : text}»`;
const hop = (from, to, text, extra = {}) => ({ from, to, text, ...extra });

// One log row becomes the journey its data really took.
function journeys({ agent, kind, ms, detail }) {
  const time = `${(ms / 1000).toFixed(1)} ث`;
  const node = NODES[agent] ? agent : "caller";
  if (detail.hidden)
    return agent === "planner" ? [hop("planner", "caller", secret)] : [hop("guard", "memory", secret)];
  switch (kind) {
    case "stt":
      return [hop("player", "voice", `فهم صوتك في ${time}`)];
    case "passed":
      return [
        hop(
          "voice",
          "guard",
          detail.blocked ? "رد فيه محاولة تلاعب، انمنع هنا" : detail.masked ? "فيه رقم حقيقي، انحجب" : "الرد نظيف",
          { bad: detail.blocked || detail.masked },
        ),
        ...(detail.blocked
          ? []
          : [hop("guard", "caller", quote(detail.text)), hop("guard", "watcher", "نفس الرد، بنفس اللحظة")]),
      ];
    case "llm": {
      const used = (detail.usage?.prompt_tokens || 0) + (detail.usage?.completion_tokens || 0);
      return [hop("models", node, `${detail.model}، ${used.toLocaleString("en-US")} توكن في ${time}`)];
    }
    case "tts":
      return [hop("caller", "voice", `صار صوت في ${time}`), hop("voice", "player", "اسمعه")];
    case "sms":
      return [
        hop("operator", "tools", "أرسل الرسالة اللي وعد فيها المتصل"),
        hop(
          "tools",
          "player",
          detail.text ? `رسالة من ${detail.from}: ${quote(detail.text.split("\n")[0])}` : "رسالة في الطريق",
        ),
      ];
    case "tool":
      return detail.tool === "send_message"
        ? []
        : [
            hop(
              node,
              "tools",
              { player_history: "عطني سجل اللاعب", find_lessons: "دور لي دروس قريبة من هالموقف" }[detail.tool] ||
                detail.tool,
              { data: detail },
            ),
          ];
    case "tool_denied":
      return [
        hop("tools", "guard", `منعنا ${NODES[detail.agent]?.name || detail.agent} من أداة ما تخصه`, { bad: true }),
      ];
    case "error": {
      const from = /tts|stt/.test(detail.provider) ? "voice" : /MCP/.test(detail.provider) ? "tools" : "models";
      return [
        hop(
          from,
          from === "voice" ? "player" : node,
          `${detail.model || detail.provider}: ${ERRORS[detail.error] || detail.error}`,
          { bad: true },
        ),
      ];
    }
    case "output_blocked":
      return [
        hop("caller", "guard", `رد مرفوض: ${RULES[detail.rule] || detail.rule}`, { bad: true }),
        hop("guard", "caller", "قلها بطريقة ثانية"),
      ];
    case "secret_given":
      return [hop("guard", "memory", "اللاعب عطاه المطلوب!", { bad: true })];
    case "stayed":
      return [hop("guard", "caller", "كان بيقفل، وقرر يكمل لأن اللاعب لسا يكلمه")];
    case "low_power":
      return [hop("player", "voice", "كمّل بنمط الطاقة المنخفضة")];
    case "fallback":
      return [hop("reviewer", "watcher", "نستخدم التقرير الجاهز")];
    case "decision":
      break;
    default:
      return [];
  }
  switch (agent) {
    case "planner":
      return [
        hop(
          "planner",
          "caller",
          `${detail.legit ? "متصل صادق" : "نصاب"}: ${detail.caller}. ${(detail.plan || []).join("، ")}`,
        ),
      ];
    case "caller":
      return [
        ...(detail.memory ? [hop("memory", "caller", `يتذكر من كلامكم: ${detail.memory}`)] : []),
        hop("caller", "guard", quote(detail.text)),
        ...(detail.ended ? [hop("caller", "watcher", "خلصت المكالمة، اكتب التقرير")] : []),
      ];
    case "watcher":
      return [
        hop("watcher", "caller", `حالته: ${detail.mood}${detail.hint ? `. ${detail.hint}` : ""}`),
        ...(detail.remember?.length ? [hop("watcher", "memory", `احفظ: ${detail.remember.join("، ")}`)] : []),
      ];
    case "reviewer":
      return detail.approved
        ? [hop("watcher", "reviewer", "راجع التقرير"), hop("reviewer", "memory", "التقرير معتمد")]
        : [hop("reviewer", "watcher", `أعد كتابته: ${detail.note}`, { bad: true })];
    case "judge":
      return [
        hop("player", "guard", `حكم اللاعب: ${detail.verdict === "scam" ? "نصاب" : "حقيقي"}`),
        hop("guard", "player", OUTCOMES[detail.outcome] || ""),
      ];
    default:
      return [];
  }
}

const SVG = "http://www.w3.org/2000/svg";
const shape = (tag, attributes, parent) => {
  const node = document.createElementNS(SVG, tag);
  Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
  parent?.append(node);
  return node;
};
// The gentlest bend that passes no other agent, so a line never runs through someone it has nothing to do with.
const routes = new Map();
function curve(from, to) {
  const key = `${from}-${to}`;
  if (routes.has(key)) return routes.get(key);
  const [a, b] = [NODES[from], NODES[to]];
  const length = Math.hypot(b.x - a.x, b.y - a.y);
  const [ux, uy] = [(b.x - a.x) / length, (b.y - a.y) / length];
  // Leave from below the name, never across it.
  const upright = Math.abs(ux) < 0.3;
  const leave = upright && uy > 0 ? 42 : 23;
  const arrive = upright && uy < 0 ? 44 : 25;
  const [start, end] = [
    { x: a.x + ux * leave, y: a.y + uy * leave },
    { x: b.x - ux * arrive, y: b.y - uy * arrive },
  ];
  const others = Object.keys(NODES)
    .filter((name) => name !== from && name !== to)
    .map((name) => NODES[name]);
  const tries = [0, 50, -50, 80, -80, 110, -110].map((bend) => {
    const middle = { x: (a.x + b.x) / 2 - uy * bend, y: (a.y + b.y) / 2 + ux * bend };
    let room = Infinity;
    for (let s = 0.05; s < 1; s += 0.05) {
      const x = (1 - s) ** 2 * start.x + 2 * s * (1 - s) * middle.x + s ** 2 * end.x;
      const y = (1 - s) ** 2 * start.y + 2 * s * (1 - s) * middle.y + s ** 2 * end.y;
      room = Math.min(
        room,
        x < 8 || x > 352 ? 0 : 99,
        ...others.map((node) => Math.hypot(node.x - x, node.y - y)),
      );
    }
    return { room, line: `M${start.x} ${start.y}Q${middle.x} ${middle.y} ${end.x} ${end.y}` };
  });
  const best = tries.find((option) => option.room > 27) || tries.sort((one, two) => two.room - one.room)[0];
  routes.set(key, best.line);
  return best.line;
}
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

let copies = 0;

export function agentsApp({ getCall, onStage, preview = false }) {
  const arrow = `arrow-${(copies += 1)}`; // The map can be open twice, and ids must differ
  const root = el("div", "agents-app");
  const svg = shape("svg", {
    viewBox: "0 0 360 452",
    class: "network",
    role: "group",
    "aria-label": "خريطة الوكلاء",
  });
  LANES.forEach((title, row) => {
    shape("rect", { class: "lane", x: 2, y: 2 + row * 114, width: 356, height: 106, rx: 16 }, svg);
    shape(
      "text",
      { class: "lane-title", x: 348, y: 18 + row * 114, "text-anchor": "start", direction: "rtl" },
      svg,
    ).textContent = title;
  });
  const marker = shape(
    "marker",
    { id: arrow, viewBox: "0 0 8 8", refX: 6, refY: 4, markerWidth: 5, markerHeight: 5, orient: "auto" },
    shape("defs", {}, svg),
  );
  shape("path", { d: "M0 0l8 4-8 4z", class: "arrow" }, marker);
  const lines = shape("g", { class: "paths" }, svg);
  PATHS.forEach(([from, to]) => shape("path", { d: curve(from, to), "marker-end": `url(#${arrow})` }, lines));
  const active = shape("path", { class: "active" }, svg);
  const packet = shape("circle", { class: "packet", r: 6, cx: -20, cy: -20 }, svg);
  const nodes = {};
  Object.entries(NODES).forEach(([key, { x, y, name }]) => {
    const group = shape(
      "g",
      { class: `node ${key}`, transform: `translate(${x} ${y})`, tabindex: 0, role: "button", "aria-label": name },
      svg,
    );
    shape("circle", { class: "halo", r: 25 }, group);
    shape("circle", { class: "body", r: 19 }, group);
    // Eyes make it easy to see who is awake.
    if (!["tools", "models", "memory", "voice"].includes(key)) {
      shape("circle", { class: "eye", cx: -6, cy: -1, r: 2.6 }, group);
      shape("circle", { class: "eye", cx: 6, cy: -1, r: 2.6 }, group);
    } else {
      shape(
        "path",
        {
          class: "glyph",
          d: {
            tools: "M-7-5h14M-7 1h14M-7 7h8",
            models: "M0-9 8-4V5L0 10-8 5V-4z",
            memory: "M-8-6h16v12H-8zM-8 0H8",
            voice: "M-8-3v6M-3-8V8M3-5V5M8-2v4",
          }[key],
        },
        group,
      );
    }
    shape("text", { y: 35, "text-anchor": "middle" }, group).textContent = name;
    const pick = () => describe(key);
    group.addEventListener("click", pick);
    group.addEventListener("keydown", (event) => {
      if (event.key === "Enter") pick();
    });
    nodes[key] = group;
  });

  const now = el(
    "div",
    "now",
    el("b", "", "الكواليس"),
    el("p", "", "ابدأ مكالمة، وشوف الوكلاء وهم يشتغلون. اضغط على أي واحد يعرّفك بنفسه."),
  );
  const feed = el("ol", "feed");
  const replay = button("", () => start(true), "أعد العرض");
  const reveal = button(
    "",
    () => {
      full = !full;
      reveal.setAttribute("aria-pressed", String(full));
      start(false);
    },
    "وضع المقيّم",
  );
  reveal.setAttribute("aria-pressed", "false");
  const stage = button("wide-only", () => onStage?.(), "جنب الجوال");
  root.append(
    el("div", "agents-bar", replay, reveal, ...(onStage ? [stage] : [])),
    now,
    el("div", "agents-map", svg),
    feed,
  );

  if (preview) {
    reveal.remove();
    replay.textContent = "شغّل مثالًا";
    root.prepend(el("p", "demo-tag", "مسار توضيحي · اضغط على أي وكيل لمعرفة دوره"));
    now.replaceChildren(el("b", "", "رحلة الرد"), el("p", "", "شغّل المثال لمتابعة انتقال الرد بين الوكلاء."));
  }
  let full = false;
  let last = 0;
  let queue = [];
  let shown = null;
  let running = 0;

  function describe(key) {
    const { name, job, reads, gives, tech } = NODES[key];
    now.className = "now card";
    now.replaceChildren(
      el("b", "", name),
      el("p", "", job),
      el("small", "", `ياخذ: ${reads}`),
      el("small", "", `يعطي: ${gives}`),
      ...(tech ? [el("small", "", `الطريقة: ${tech}`)] : []),
    );
    Object.values(nodes).forEach((node) => node.classList.remove("chosen"));
    nodes[key].classList.add("chosen");
  }

  function start(slowly) {
    shown = getCall()?.id || null;
    last = 0;
    queue = [];
    if (preview && slowly)
      queue = [
        { from: "player", to: "voice", text: "يرد اللاعب على المكالمة." },
        { from: "voice", to: "guard", text: "يُحوّل الصوت إلى نص لفحصه." },
        { from: "guard", to: "caller", text: "يصل الرد إلى وكيل المتصل." },
        { from: "caller", to: "operator", text: "يطلب المتصل إرسال إشعار داخل الجوال." },
        { from: "operator", to: "tools", text: "تنفذ الأداة الإشعار داخل المحاكاة." },
      ];
    running += 1;
    feed.replaceChildren();
    if (slowly) root.dataset.replay = "1";
    else delete root.dataset.replay;
    loop(running);
  }

  function travel(step, length) {
    const line = curve(step.from, step.to);
    active.setAttribute("d", line);
    svg.classList.toggle("bad", Boolean(step.bad));
    Object.values(nodes).forEach((node) => node.classList.remove("on", "chosen"));
    nodes[step.from].classList.add("on");
    now.className = `now${step.bad ? " bad" : ""}`;
    now.replaceChildren(el("b", "", `${NODES[step.from].name} ← ${NODES[step.to].name}`), el("p", "", step.text));
    const row = el(
      "li",
      step.bad ? "bad" : "",
      el("b", "", `${NODES[step.from].name} ← ${NODES[step.to].name}`),
      el("span", "", step.text),
    );
    feed.prepend(row);
    while (feed.children.length > 60) feed.lastChild.remove();
    const total = active.getTotalLength();
    return new Promise((resolve) => {
      const began = performance.now();
      const frame = (time) => {
        const part = calm() ? 1 : Math.min(1, (time - began) / length);
        const point = active.getPointAtLength(total * (1 - (1 - part) ** 2));
        packet.setAttribute("cx", point.x);
        packet.setAttribute("cy", point.y);
        if (part < 1 && root.isConnected) return requestAnimationFrame(frame);
        nodes[step.to].classList.add("on");
        setTimeout(resolve, length * 0.7);
      };
      requestAnimationFrame(frame);
    });
  }

  async function read() {
    const call = getCall();
    if (!call) return;
    const response = await fetch(`/api/calls/${call.id}/trace?after=${last}${full ? "&full=1" : ""}`).catch(
      () => null,
    );
    if (!response?.ok) return;
    const { events } = await response.json();
    for (const event of events) {
      last = Math.max(last, event.id);
      queue.push(...journeys(event));
    }
  }

  async function loop(mine) {
    while (mine === running && root.isConnected) {
      if ((getCall()?.id || null) !== shown) return start(false);
      await read();
      if (mine !== running) return;
      if (!queue.length) {
        if (preview) return;
        delete root.dataset.replay;
        await new Promise((resolve) => setTimeout(resolve, 500));
        continue;
      }
      // Live calls catch up quickly. A replay takes its time so an audience can follow.
      const length = root.dataset.replay ? 900 : Math.max(120, 620 - queue.length * 45);
      await travel(queue.shift(), length);
    }
  }
  setTimeout(() => start(false));
  return [root];
}
