import { parts, portrait, tile, lightbox } from "./memories.js";
// App-specific views. Only session-local data is edited by the simulated controls.
import { $, button, el, icon, initial, px, py } from "./kit.js";
import { daysAhead, dayName, monthName } from "./dates.js";
const box = (cls, ...kids) => el("div", cls, ...kids),
  label = (t) => el("small", "", t),
  bold = (t) => el("b", "", t);
const btn = (text, fn, cls = "action") => button(cls, fn, text);
const input = (placeholder, type = "text", value = "") =>
  Object.assign(el("input", "find"), { placeholder, type, value, maxLength: 180 });
const glyphs = {
  home: "M3 10L12 3L21 10V21H15V14H9V21H3Z",
  user: "M8 8a4 4 0 1 0 8 0a4 4 0 1 0 -8 0M4 21a8 7 0 0 1 16 0",
  chat: "M3 4H21V17H10L5 21V17H3ZM7 9H17M7 13H13",
  bag: "M4 7H20L21 21H3ZM8 9V6a4 4 0 0 1 8 0v3",
  star: "M12 2L15 9L22 10L17 15L18 22L12 18L6 22L7 15L2 10L9 9Z",
  work: "M3 7H21V21H3ZM8 7V3H16V7M3 12Q12 17 21 12M12 13V16",
  save: "M6 3H18V21L12 16L6 21Z",
  call: "M4 3H8L10 8L7 10Q9 15 14 17L16 14L21 16V20Q4 23 3 4Z",
  clock: "M12 2A10 10 0 1 1 11.99 2M12 6V12L16 14",
  list: "M4 6H20M4 12H20M4 18H20",
  plus: "M12 4V20M4 12H20",
  heart: "M12 21L4 13C-2 5 7 0 12 7C17 0 26 5 20 13Z",
  pin: "M12 22Q4 14 4 10A8 8 0 0 1 20 10Q20 14 12 22M12 7a3 3 0 1 0 .01 0",
  card: "M2 5H22V19H2ZM2 10H22M6 15H10",
  graph: "M4 21V12M12 21V4M20 21V9",
  bell: "M4 17H20L18 14V9A6 6 0 1 0 6 9V14ZM10 21H14",
};
function mark(k) {
  const node = el("span", "mark");
  node.innerHTML =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"><path d="' +
    glyphs[k] +
    '"/></svg>';
  return node;
}
function nav(p, id, items) {
  const s = p.ui,
    selected = s.tabs[id] || 0;
  if (!p.renderingPreview)
    $("app-foot").append(
      box(
        "tabline",
        ...items.map(([text, k], i) =>
          button(
            i === selected ? "on" : "",
            () => {
              s.tabs[id] = i;
              p.open(id);
              $("app-body").scrollTop = 0;
            },
            mark(k),
            text,
          ),
        ),
      ),
    );
  return selected;
}
function photo(i, cls = "") {
  const d = box("catalog-shot " + cls);
  d.style.backgroundPosition = ((i % 4) * 100) / 3 + "% " + (Math.floor(i / 4) * 100) / 3 + "%";
  return d;
}
function entry(title, sub, fn, leading = null, tail = "‹") {
  return button(
    "item",
    fn,
    ...(leading ? [leading] : []),
    box("description", bold(title), label(sub)),
    el("span", "item-end", tail),
  );
}
function choice(labels, select, render) {
  const root = box("filters");
  const update = (i) => {
    [...root.children].forEach((n, j) => n.classList.toggle("on", i === j));
    render(i);
  };
  labels.forEach((t, i) => root.append(btn(t, () => update(i), i === select ? "on" : "")));
  return root;
}
function browse(field, rows, matches) {
  const area = box("browse");
  const render = () => {
    const visible = rows.filter((r, i) => matches(i, field.value.trim().toLowerCase()));
    area.replaceChildren(...(visible.length ? visible : [box("nothing", "ما فيه نتائج")]));
  };
  field.oninput = render;
  render();
  return area;
}
function face(name) {
  const a = el("span", "avatar", initial(name));
  a.style.background =
    "linear-gradient(155deg,hsl(" +
    name.charCodeAt(name.length - 1) * 37 +
    " 52% 67%),hsl(" +
    name.charCodeAt(0) * 41 +
    " 42% 32%))";
  return a;
}
function note(text) {
  return box("evidence", text);
}
function editor(fields, save, del) {
  const form = el(
    "form",
    "editor",
    ...fields.map(([t, f]) => el("label", "", t, f)),
    Object.assign(el("button", "action", "حفظ"), { type: "submit" }),
  );
  form.onsubmit = (e) => {
    e.preventDefault();
    save();
  };
  if (del) form.append(btn("حذف", del, "remove"));
  return form;
}
export function session() {
  return {
    tabs: {},
    favorites: new Set(),
    stars: new Set(),
    saved: new Set(),
    comments: {},
    bag: {},
    food: {},
    likes: new Set(),
    heart: new Set(),
    filter: {},
    quote: {},
    zoom: 1,
  };
}
export function inbox(p, id, list, thread) {
  const s = p.ui,
    chat = id === "chats";
  if (thread) {
    p.unread.delete(thread);
    const convo = list.find((t) => t.from === thread),
      msgs = convo.messages;
    let day = "";
    const rows = [];
    msgs.forEach((m) => {
      const when = m.when || new Date(),
        today = new Date();
      const date =
        when.toDateString() === today.toDateString()
          ? "اليوم"
          : when.toDateString() === daysAhead(-1).toDateString()
            ? "أمس"
            : dayName(when);
      if (day !== date) {
        rows.push(box("daybreak", date));
        day = date;
      }
      const voice = m.text.startsWith("🎤");
      const { sender, body } = chat ? parts(convo, m) : { body: m.text };
      const b = voice ? p.voiceNote(m.text) : el("div", "bubble", body);
      if (m.media)
        b.prepend(
          button(
            "inline-photo",
            (e) => {
              e.stopPropagation();
              lightbox(m.media);
            },
            tile(m.media),
          ),
        );
      if (chat && convo.people.length && !m.me) {
        const name = el("b", "group-author", sender);
        name.style.color = ["#ffbc77", "#69e2c1", "#d3a0ff", "#94cafa"][
          Math.max(0, convo.people.indexOf(sender)) % 4
        ];
        b.prepend(name);
      }
      if (m.reply) b.prepend(box("quoted", m.reply));
      const ts = m.when
        ? when.toLocaleTimeString("ar-SA-u-nu-latn", { hour: "numeric", minute: "2-digit" })
        : m.at;
      const row = box("bubble-row" + (m.me ? " me" : ""), b, el("time", "", ts + (m.me && chat ? "  ✓✓" : "")));
      if (chat) {
        row.classList.add("wd-row");
        if (convo.people.length && !m.me) row.prepend(portrait(sender));
        if (m.reaction) b.append(el("span", "reaction", m.reaction));
      }
      if (!voice) {
        const actions = box("msg-actions");
        actions.hidden = true;
        b.onclick = () => {
          const show = actions.hidden;
          $("app-body")
            .querySelectorAll(".msg-actions")
            .forEach((a) => (a.hidden = true));
          actions.hidden = !show;
          if (show) actions.scrollIntoView({ block: "nearest" });
        };
        actions.append(
          btn(
            "نسخ",
            async () => {
              try {
                await navigator.clipboard.writeText(m.text);
                p.handlers.toast("تم النسخ");
              } catch {
                p.handlers.toast("حدّد النص لنسخه");
              }
            },
            "",
          ),
          btn(
            s.stars.has(m) ? "إلغاء التمييز" : "تمييز",
            () => {
              flip(s.stars, m);
              p.open(id, thread);
            },
            "",
          ),
        );
        if (chat) {
          const emojis = box(
            "react-bar",
            ...["❤️", "😂", "👍", "😮", "😢"].map((em) =>
              btn(
                em,
                () => {
                  m.reaction = m.reaction === em ? null : em;
                  p.open(id, thread);
                },
                "",
              ),
            ),
          );
          actions.prepend(emojis);
          const reply = () => {
            s.quote[thread] = sender + " · " + body;
            p.open(id, thread);
            $("app-foot").querySelector("input").focus();
          };
          actions.append(btn("رد", reply, ""));
          let x = null;
          b.onpointerdown = (e) => {
            if(e.target.closest(".inline-photo"))return;
            x = px(e);
            b.setPointerCapture(e.pointerId);
          };
          b.onpointermove = (e) => {
            if (x !== null) b.style.translate = Math.min(0, Math.max(-85, px(e) - x)) + "px";
          };
          b.onpointercancel = () => {
            x = null;
            b.style.translate = "";
          };
          b.onpointerup = (e) => {
            const hit = x !== null && x - px(e) > 56;
            x = null;
            b.style.translate = "";
            if (hit) reply();
          };
        }
        if (s.stars.has(m)) row.classList.add("starred");
        row.append(actions);
      }
      rows.push(row);
      if (m.location !== undefined)
        rows.push(
          btn(
            "فتح في الخرائط",
            () => {
              s.place = m.location;
              s.route = true;
              p.open("maps");
            },
            "text-action",
          ),
        );
    });
    if (chat && s.quote[thread])
      $("app-foot").prepend(
        btn(
          "×  " + s.quote[thread],
          () => {
            delete s.quote[thread];
            p.open(id, thread);
          },
          "quoted one-line",
        ),
      );
    if (!chat) {
      const target = {
        DeeraBank: "bank",
        WASL: "telecom",
        HABBA: "shop",
        TardExp: "shop",
        DarSakan: "homes",
        SouqAlHay: "market",
        LinkedOut: "linkedout",
        UfuqAlMada: "linkedout",
      }[thread];
      if (target)
        rows.push(
          btn(
            "فتح " + p.appNames.find(([id]) => id === target)[1],
            () => {
              s.tabs[target] = ["shop", "market", "homes"].includes(target) ? 2 : target === "linkedout" ? 1 : 0;
              p.open(target);
            },
            "text-action",
          ),
        );
    }
    return rows;
  }
  const tab = chat
    ? nav(p, id, [
        ["الدردشات", "chat"],
        ["المكالمات", "call"],
        ["المميزة", "star"],
        ["حسابي", "user"],
      ])
    : 0;
  if (tab === 1)
    return [
      box("section-title", "الأخيرة"),
      ...p.data.recents.map((r) =>
        entry(r.from, r.missed ? "مكالمة فائتة" : "واردة", () => p.open("dialer", r.from), face(r.from), r.at),
      ),
    ];
  if (tab === 3)
    return [
      box("profile", face(p.data.identity.name), bold(p.data.identity.name), label("متاح")),
      entry(
        "الرسائل المميزة",
        s.stars.size + " رسالة",
        () => {
          s.tabs[id] = 2;
          p.open(id);
        },
        mark("star"),
      ),
      entry("الإشعارات", p.silent ? "صامت" : "مفعّلة", () => p.open("settings"), mark("bell")),
    ];
  const field = input(chat ? "بحث في الدردشات" : "بحث في الرسائل", "search");
  let filter = tab === 2 ? 0 : s.filter[id] || 0;
  const rows = list.map((t) => {
    const last = t.messages.at(-1),
      unread = p.unread.has(t.from),
      draft = p.drafts.get(t.from);
    const preview =
      tab === 2 ? t.messages.find((m) => s.stars.has(m))?.text : draft ? "مسودة · " + draft : last.text;
    const row = entry(
      t.from,
      preview || last.text,
      () => p.open(id, t.from),
      chat ? portrait(t.from) : t.icon ? icon(t.icon) : face(t.from),
      last.at,
    );
    if (unread) row.classList.add("new-msg");
    if (chat && t.people?.length) row.classList.add("group-item");
    return row;
  });
  const area = browse(field, rows, (i, q) => {
    const t = list[i];
    return (
      (tab !== 2 || t.messages.some((m) => s.stars.has(m))) &&
      (!filter ||
        (filter === 1 && p.unread.has(t.from)) ||
        (filter === 2 && t.messages.some((m) => s.stars.has(m))) ||
        (filter === 3 && t.people?.length)) &&
      [t.from, ...t.messages.map((m) => m.text)].some((a) => a.toLowerCase().includes(q))
    );
  });
  const chips = choice(["الكل", "غير مقروءة", "المميزة", ...(chat ? ["المجموعات"] : [])], filter, (i) => {
    s.filter[id] = filter = i;
    field.oninput();
  });
  return [field, ...(tab === 2 ? [box("section-title", "المحادثات المميزة")] : [chips]), area];
}
// What changed in this app because of a message that arrived, such as a payment waiting for its code.
function news(p, id) {
  const u = p.updates.get(id);
  if (!u) return [];
  return [
    box(
      "record update",
      box("inline", bold("وصلك الحين"), label(u.at)),
      el("p", "", u.text),
      btn("فتح الرسالة", () => p.open("messages", u.from), "text-action"),
    ),
  ];
}
function record(p, id, body) {
  const r = p.data.records?.[id];
  // The news can replace what the app said before, so the two never disagree.
  if (p.updates.get(id)?.instead) body = "";
  if (!r) return body ? note(body) : "";
  const panel = box(
    "record",
    bold(r.title),
    ...r.fields.map(([k, v]) => box("inline", label(k), el("b", "", v))),
    ...(body ? [el("p", "", body)] : []),
  );
  if (r.appointment)
    panel.append(
      btn(
        "فتح الموعد في التقويم",
        () => {
          const e = p.data.events.find((e) => e.text === r.appointment);
          if (!e) return p.handlers.toast("الموعد غير موجود");
          p.picked = daysAhead(e.in);
          p.month = new Date(p.picked.getFullYear(), p.picked.getMonth(), 1);
          p.open("calendar");
        },
        "text-action",
      ),
    );
  return panel;
}
const flip = (set, key) => {
  if (!set.delete(key)) set.add(key);
};
const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => [d.getFullYear(), pad(d.getMonth() + 1), pad(d.getDate())].join("-");
// The marks keep the minus sign before the number inside Arabic text
const money = (n) => "\u2066" + Number(n).toLocaleString("en-US", { minimumFractionDigits: 2 }) + "\u2069 ر.س";
function dashboard(title, value, sub) {
  return box("hero", label(title), el("strong", "", value), label(sub));
}
export const interiors = {
  calendar(detail) {
    const s = this.ui;
    this.picked ??= daysAhead(0);
    this.month ??= new Date(this.picked.getFullYear(), this.picked.getMonth(), 1);
    const events = this.data.events,
      open = (e) => {
        s.event = e;
        this.open("calendar", e ? "تفاصيل الموعد" : "موعد جديد");
      };
    if (detail) {
      const e = s.event,
        field = input("عنوان الموعد", "text", e?.text || ""),
        date = input("التاريخ", "date", iso(e ? daysAhead(e.in) : this.picked)),
        time = input("الوقت", "time", e?.time || "");
      if (e && !time.value) {
        const m = e.at.match(/(\d+):(\d+)/);
        if (m) time.value = pad((+m[1] % 12) + (e.at.includes("م") ? 12 : 0)) + ":" + m[2];
      }
      field.required = date.required = true;
      const exit = () => this.open("calendar");
      return [
        editor(
          [
            ["العنوان", field],
            ["التاريخ", date],
            ["الوقت", time],
          ],
          () => {
            if (!field.value.trim()) return;
            const d = new Date(date.value + "T00:00:00");
            const item = {
              text: field.value.trim(),
              in: Math.round((d - daysAhead(0)) / 86400000),
              at: time.value || "طول اليوم",
              time: time.value,
            };
            if (e) Object.assign(e, item);
            else events.push(item);
            events.sort((a, b) => a.in - b.in || a.at.localeCompare(b.at));
            this.picked = d;
            this.month = new Date(d.getFullYear(), d.getMonth(), 1);
            exit();
          },
          e
            ? () => {
                if (e.homeKey) s.saved.delete(e.homeKey);
                events.splice(events.indexOf(e), 1);
                exit();
              }
            : null,
        ),
      ];
    }
    const m = this.month,
      year = m.getFullYear(),
      mo = m.getMonth();
    const move = (n) => {
      this.picked = n ? new Date(year, mo + n, 1) : daysAhead(0);
      this.month = new Date(this.picked.getFullYear(), this.picked.getMonth(), 1);
      this.open("calendar");
    };
    const on = (d) => events.filter((e) => iso(daysAhead(e.in)) === iso(d));
    const grid = box(
      "days",
      ..."حنثرخجس".split("").map(label),
      ...Array(m.getDay())
        .fill(0)
        .map(() => el("i")),
    );
    for (let i = 1; i <= new Date(year, mo + 1, 0).getDate(); i++) {
      const d = new Date(year, mo, i);
      grid.append(
        btn(
          i,
          () => {
            this.picked = d;
            this.open("calendar");
          },
          [
            +d === +daysAhead(0) ? "today" : "",
            +d === +this.picked ? "picked" : "",
            on(d).length ? "busy" : "",
          ].join(" "),
        ),
      );
    }
    const chosen = on(this.picked);
    $("app-foot").append(
      box(
        "inline",
        btn("اليوم", () => move(0), "text-action"),
        btn("＋ إضافة موعد", () => open(null), "text-action"),
      ),
    );
    return [
      box(
        "inline",
        btn("❮", () => move(-1), "text-action"),
        el("h3", "", monthName(m)),
        btn("❯", () => move(1), "text-action"),
      ),
      grid,
      box("section-title", dayName(this.picked)),
      ...(chosen.length
        ? chosen.map((e) => entry(e.text, e.at, () => open(e), mark("clock")))
        : [box("nothing", "لا توجد مواعيد")]),
      box("section-title", "القادمة"),
      ...events
        .filter((e) => daysAhead(e.in) > this.picked)
        .map((e) => entry(e.text, dayName(daysAhead(e.in)), () => open(e), null, e.at)),
    ];
  },
  alarm(detail) {
    const s = this.ui,
      list = this.data.alarms,
      exit = () => this.open("alarm");
    if (detail) {
      const a = s.editAlarm,
        t = input("الوقت", "time", a ? a.time.padStart(5, "0") : "07:30"),
        name = input("منبه", "text", a?.label || "");
      t.required = true;
      return [
        editor(
          [
            ["الوقت", t],
            ["التسمية", name],
          ],
          () => {
            const v = { time: t.value, label: name.value, on: true };
            if (a) Object.assign(a, v);
            else list.push(v);
            list.sort((a, b) => a.time.padStart(5, "0").localeCompare(b.time.padStart(5, "0")));
            exit();
          },
          a
            ? () => {
                list.splice(list.indexOf(a), 1);
                exit();
              }
            : null,
        ),
      ];
    }
    const tab = nav(this, "alarm", [
      ["المنبه", "bell"],
      ["ساعة الإيقاف", "clock"],
    ]);
    if (tab) {
      const out = box("chrono"),
        tick = () => {
          const ms = (s.elapsed || 0) + (s.start ? Date.now() - s.start : 0);
          out.textContent =
            pad(Math.floor(ms / 60000)) +
            ":" +
            pad(Math.floor(ms / 1000) % 60) +
            "." +
            pad(Math.floor(ms / 10) % 100);
          if (out.isConnected && s.start) requestAnimationFrame(tick);
        };
      requestAnimationFrame(tick);
      return [
        out,
        box(
          "inline",
          btn(s.start ? "إيقاف" : "بدء", () => {
            if (s.start) {
              s.elapsed = (s.elapsed || 0) + Date.now() - s.start;
              s.start = 0;
            } else s.start = Date.now();
            exit();
          }),
          btn(
            "تصفير",
            () => {
              s.elapsed = s.start = 0;
              exit();
            },
            "text-action",
          ),
        ),
      ];
    }
    const edit = (a) => {
      s.editAlarm = a;
      this.open("alarm", a ? "تعديل المنبه" : "إضافة منبه");
    };
    return [
      box(
        "inline",
        bold("المنبهات"),
        btn("＋", () => edit(null), "text-action"),
      ),
      ...list.map((a) => {
        const toggle = btn(
          "",
          () => {
            a.on = !a.on;
            exit();
          },
          "switch",
        );
        toggle.setAttribute("role", "switch");
        toggle.setAttribute("aria-label", a.time);
        toggle.setAttribute("aria-checked", String(a.on));
        const [h, m] = a.time.split(":");
        return box(
          "alarm-item" + (a.on ? "" : " muted"),
          button(
            "",
            () => edit(a),
            box("alarm-time", (h % 12 || 12) + ":" + m, label(h >= 12 ? " م" : " ص")),
            label(a.label || "منبه"),
          ),
          toggle,
        );
      }),
    ];
  },
  bank(detail) {
    const { bank: b, transactions: tx } = this.data,
      s = this.ui;
    if (detail === "تفاصيل العملية") {
      const t = s.transaction;
      return [
        dashboard(t.text, money(t.amount), t.at),
        note("بطاقة مدى  " + b.masked),
        entry(
          "كشف الحساب",
          "عرض كل العمليات",
          () => {
            s.tabs.bank = 1;
            this.open("bank");
          },
          mark("list"),
        ),
      ];
    }
    if (detail === "بيانات الحساب")
      return [
        dashboard("الحساب الجاري", this.data.identity.name, b.masked),
        this.copyRow("الآيبان", b.iban),
        this.copyRow("رقم الحساب", b.account),
        entry("البطاقة", b.masked, () => this.open("bank", "بطاقاتي"), mark("card")),
      ];
    if (detail) return this.cards();
    const tab = nav(this, "bank", [
      ["الرئيسية", "home"],
      ["العمليات", "list"],
      ["البطاقات", "card"],
    ]);
    if (tab === 2) return this.cards();
    const rows = tx.map((t) =>
      entry(
        t.text,
        t.at,
        () => {
          s.transaction = t;
          this.open("bank", "تفاصيل العملية");
        },
        mark(t.amount.startsWith("-") ? "card" : "graph"),
        money(t.amount),
      ),
    );
    if (tab === 1) {
      const f = input("بحث بالاسم أو المبلغ", "search");
      return [f, browse(f, rows, (i, q) => (tx[i].text + tx[i].amount).toLowerCase().includes(q))];
    }
    const tile = dashboard("الرصيد المتاح", s.mask ? "••••••" : money(b.balance), "الحساب الجاري    " + b.masked);
    tile.append(
      btn(
        s.mask ? "إظهار" : "إخفاء",
        () => {
          s.mask = !s.mask;
          this.open("bank");
        },
        "mask",
      ),
    );
    return [
      tile,
      box(
        "shortcuts",
        ...[
          ["بيانات الحساب", "list"],
          ["بطاقاتي", "card"],
        ].map(([t, k]) => button("", () => this.open("bank", t), mark(k), t)),
        button(
          "",
          () => {
            s.tabs.bank = 1;
            this.open("bank");
          },
          mark("graph"),
          "كشف الحساب",
        ),
      ),
      ...news(this, "bank"),
      record(this, "bank", b.pending),
      box("section-title", "أحدث العمليات"),
      ...rows.slice(0, 5),
    ];
  },
  telecom(detail) {
    const t = this.data.telecom;
    const due = t.settled ? "0" : t.bill;
    const tab = detail
      ? 0
      : nav(this, "telecom", [
          ["رقمي", "home"],
          ["الفواتير", "card"],
          ["الخدمات", "list"],
        ]);
    if (detail)
      return [
        dashboard("فاتورة " + t.plan, t.bill + " ر.س", t.line),
        note(t.settled ? "فاتورة مسددة بالكامل · المتبقي 0 ر.س" : "السداد من داخل تطبيق وصل فقط"),
        entry(
          "عرض طلباتي",
          t.note,
          () => {
            this.ui.tabs.telecom = 2;
            this.open("telecom");
          },
          mark("list"),
        ),
      ];
    const bill = entry(
      t.settled ? "الفاتورة مسددة" : "الفاتورة الحالية",
      t.plan,
      () => this.open("telecom", "تفاصيل الفاتورة"),
      mark("card"),
      t.bill + " ر.س  ‹",
    );
    if (tab === 1) return [dashboard("المبلغ المستحق", due + " ر.س", t.line), bill];
    if (tab === 2)
      return [
        box("section-title", "طلباتي وبلاغاتي"),
        ...news(this, "telecom"),
        record(this, "telecom", t.note),
        box("section-title", "إدارة الشريحة"),
        note(t.line + "  ·  الشريحة نشطة"),
        bill,
      ];
    const meter = box("data-dial", bold(t.left), label("جيجا متبقية"));
    meter.style.setProperty("--ratio", (100 * t.left) / t.total + "%");
    return [
      box("inline", bold(t.plan), el("b", "ltr", t.line)),
      box("sim", meter, label("استخدمت " + (t.total - t.left) + " من " + t.total + " جيجا")),
      ...news(this, "telecom"),
      bill,
      record(this, "telecom", t.note),
      ...(t.bonus
        ? [
            btn(t.active ? "تم تفعيل العرض · 6 أشهر" : "تفعيل ضعف الإنترنت لنفس السعر", () => {
              if (!t.active) {
                t.left += t.bonus;
                t.total += t.bonus;
                t.active = true;
                this.open("telecom");
              }
            }),
          ]
        : []),
      btn("إدارة الخدمات", () => {
        this.ui.tabs.telecom = 2;
        this.open("telecom");
      }),
    ];
  },
  maps() {
    const s = this.ui,
      list = this.data.places,
      p = list[s.place || 0],
      f = input("ابحث عن مكان", "search");
    const map = box("street-map"),
      canvas = box("map-canvas");
    const show = (i) => {
      s.place = i;
      s.route = false;
      this.open("maps");
    };
    let offsetX = 0,
      offsetY = 0,
      drag;
    const pan = (x, y) => {
      const rangeX = map.clientWidth * (s.zoom - 1),
        rangeY = map.clientHeight * (s.zoom - 1);
      offsetX = Math.min((rangeX * p.x) / 100, Math.max((-rangeX * (100 - p.x)) / 100, x));
      offsetY = Math.min((rangeY * p.y) / 100, Math.max((-rangeY * (100 - p.y)) / 100, y));
      canvas.style.translate = offsetX + "px " + offsetY + "px";
    };
    const zoom = (d) => {
      s.zoom = Math.max(1, Math.min(2.5, s.zoom + d));
      canvas.style.scale = s.zoom;
      canvas.style.transformOrigin = p.x + "% " + p.y + "%";
      canvas.style.touchAction = s.zoom > 1 ? "none" : "pan-y";
      pan(0, 0);
    };
    canvas.onpointerdown = (e) => {
      if (s.zoom === 1 || e.target.closest("button")) return;
      drag = [px(e) - offsetX, py(e) - offsetY];
      canvas.setPointerCapture(e.pointerId);
    };
    canvas.onpointermove = (e) => {
      if (drag) pan(px(e) - drag[0], py(e) - drag[1]);
    };
    canvas.onpointerup = canvas.onpointercancel = () => (drag = null);
    const [h] = list;
    const route = el("div", "road");
    route.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none"><path d="M-8 33Q41 35 54 46T110 58" fill="none" stroke="#a7d9f8" stroke-width="5"/><path d="M0 53H100M38 0V100M0 74H100M72 0V100" fill="none" stroke="#fff" stroke-width="3"/>${s.route ? `<path d="M${h.x} ${h.y}H38V${p.y}H${p.x}" stroke="#1474fc" stroke-width="1.7" fill="none" stroke-linejoin="round"/>` : ""}</svg>`;
    canvas.append(route);
    list.forEach((a, i) => {
      const pin = button("point" + (p === a ? " active" : ""), () => show(i), mark("pin"), a.text);
      pin.style.left = a.x + "%";
      pin.style.top = a.y + "%";
      canvas.append(pin);
    });
    zoom(0);
    map.append(
      canvas,
      box(
        "map-tools",
        btn("＋", () => zoom(0.25), ""),
        btn("−", () => zoom(-0.25), ""),
        button(
          "",
          () => {
            s.zoom = 1;
            show(0);
          },
          mark("home"),
        ),
      ),
    );
    const results = browse(
      f,
      list.map((a, i) => entry(a.text, a.note, () => show(i), mark("pin"))),
      (i, q) => list[i].text.includes(q),
    );
    results.hidden = true;
    const search = f.oninput;
    f.oninput = () => {
      results.hidden = !f.value;
      search();
    };
    return [
      f,
      results,
      map,
      box(
        "map-info",
        el("h3", "", p.text),
        el("p", "", p.note),
        p === h
          ? label("موقعك الحالي")
          : btn(s.route ? "إنهاء المسار" : "الاتجاهات من البيت", () => {
              s.route = !s.route;
              this.open("maps");
            }),
      ),
      ...list.map((a, i) => entry(a.text, a.note, () => show(i), mark("pin"))),
    ];
  },
  linkedout(detail) {
    const s = this.ui,
      d = this.data;
    const posts = d.posts;
    if (detail === "منشور جديد") {
      const field = Object.assign(el("textarea", "post-draft"), {
        placeholder: "عن ماذا تريد أن تتحدث؟",
        maxLength: 450,
        value: s.postDraft || "",
      });
      field.oninput = () => (s.postDraft = field.value);
      return [
        box("feed-head", face(d.identity.name), bold(d.identity.name)),
        field,
        label("سيظهر داخل هذا الجوال فقط"),
        btn("نشر", () => {
          if (!field.value.trim()) return;
          posts.push({ by: d.identity.name + "، أنت", text: field.value.trim(), mine: true });
          s.postDraft = "";
          this.open("linkedout");
        }),
      ];
    }
    if (detail) {
      const i = s.post,
        p = posts[i],
        comments = (s.comments[i] ??= []),
        field = input("أضف تعليقًا");
      const submit = () => {
        if (!field.value.trim()) return;
        comments.push(field.value.trim());
        this.open("linkedout", detail);
      };
      field.onkeydown = (e) => {
        if (e.key === "Enter") submit();
      };
      return [
        entry(
          p.by,
          "عرض شبكتي",
          () => {
            s.tabs.linkedout = 3;
            this.open("linkedout");
          },
          face(p.by),
        ),
        box("post-text", p.text),
        box("section-title", "التعليقات"),
        ...comments.map((t) => box("comment", bold(d.identity.name), t)),
        field,
        btn("نشر التعليق", submit),
      ];
    }
    const tab = nav(this, "linkedout", [
      ["الرئيسية", "home"],
      ["الوظائف", "work"],
      ["المحفوظات", "save"],
      ["شبكتي", "user"],
    ]);
    if (tab === 1)
      return [
        box("section-title", "طلباتي"),
        ...news(this, "linkedout"),
        record(this, "linkedout", d.application),
        box("section-title", "فرص مقترحة"),
        ...["محلل أعمال مبتدئ", "مصمم تجارب رقمية", "أخصائي بيانات"].map((t, i) =>
          entry(
            t,
            "الرياض · دوام كامل",
            () => {
              flip(s.saved, t);
              this.open("linkedout");
            },
            mark("work"),
            s.saved.has(t) ? "تم الحفظ" : "حفظ",
          ),
        ),
      ];
    if (tab === 3)
      return [
        box("profile", face(d.identity.name), bold(d.identity.name), label("الرياض، السعودية")),
        box("section-title", "أشخاص قد تعرفهم"),
        ...posts.map((p) =>
          entry(
            p.by.split("،")[0],
            p.by.split("،")[1] || "",
            () => {
              flip(s.heart, p.by);
              this.open("linkedout");
            },
            face(p.by),
            s.heart.has(p.by) ? "متابَع" : "＋ متابعة",
          ),
        ),
      ];
    const f = input("البحث في المنشورات", "search");
    const cards = posts.map((p, i) => {
      const open = () => {
        s.post = i;
        this.open("linkedout", "المنشور");
      };
      const [name, job] = p.by.split("،");
      const like = () => {
        flip(s.likes, i);
        this.open("linkedout");
      };
      return box(
        "feed-post",
        entry(name, (job || "") + " · " + (p.mine ? "الآن" : i + 1 + " س"), open, face(name), ""),
        btn(p.text, open, "post-text"),
        box(
          "inline",
          label((p.mine ? 0 : 13 + i * 42) + Number(s.likes.has(i)) + " إعجاب"),
          label((s.comments[i]?.length || 0) + " تعليق"),
        ),
        box(
          "post-tools",
          button(s.likes.has(i) ? "on" : "", like, mark("heart"), "إعجاب"),
          button("", open, mark("chat"), "تعليق"),
          button(
            s.saved.has(i) ? "on" : "",
            () => {
              flip(s.saved, i);
              this.open("linkedout");
            },
            mark("save"),
            s.saved.has(i) ? "محفوظ" : "حفظ",
          ),
        ),
      );
    });
    if (tab === 2)
      return [
        box("section-title", "المحفوظات"),
        ...(Array.from(s.saved).some((k) => typeof k === "number" || !/^homes|^market/.test(k))
          ? [...s.saved]
              .filter((k) => typeof k === "number" || !/^homes|^market/.test(k))
              .map((k) =>
                typeof k === "number"
                  ? cards[k]
                  : entry(
                      k,
                      "وظيفة محفوظة",
                      () => {
                        s.tabs.linkedout = 1;
                        this.open("linkedout");
                      },
                      mark("work"),
                    ),
              )
          : [box("nothing", "احفظ منشورًا أو وظيفة لعرضها هنا")]),
      ];
    const feed = cards
      .map((card, i) => ({ card, post: posts[i] }))
      .sort((a, b) => Number(!!b.post.mine) - Number(!!a.post.mine));
    return [
      box(
        "feed-head",
        face(d.identity.name),
        f,
        button("compose", () => this.open("linkedout", "منشور جديد"), mark("plus"), "نشر"),
      ),
      entry(
        "حالة التقديم",
        this.updates.get("linkedout")?.text || d.application,
        () => {
          s.tabs.linkedout = 1;
          this.open("linkedout");
        },
        mark("work"),
      ),
      browse(
        f,
        feed.map((r) => r.card),
        (i, q) => (feed[i].post.text + feed[i].post.by).toLowerCase().includes(q),
      ),
    ];
  },
  food(detail) {
    const s = this.ui,
      menu = this.data.menu,
      cart = s.food;
    const stores = [
      ["برجر الحارة", "برجر · أمريكي", 0, [0, 2, 4]],
      ["مذاق نجد", "كبسة · سعودي", 1, [1, 3, 4]],
      ["ورقة", "سلطات · صحي", 3, [3, 2, 4]],
    ];
    const total = () => menu.reduce((n, m, i) => n + (cart[i] || 0) * m.price, 0);
    const go = (t) => this.open("food", t);
    const dish = (i) => {
      const m = menu[i],
        change = (by) => {
          cart[i] = Math.max(0, (cart[i] || 0) + by);
          go(detail);
        };
      return box(
        "meal",
        photo(i),
        box("description", bold(m.text), label(m.note), bold(m.price + " ر.س")),
        box(
          "qty",
          ...(cart[i] ? [btn("−", () => change(-1), ""), bold(cart[i])] : []),
          btn("+", () => change(1), ""),
        ),
      );
    };
    if (detail === "السلة") {
      if (!total())
        return [
          box("nothing", "السلة فارغة"),
          btn("تصفح المطاعم", () => {
            s.tabs.food = 0;
            go(null);
          }),
        ];
      return [
        box("section-title", stores[s.restaurant][0]),
        ...menu.flatMap((m, i) => (cart[i] ? [dish(i)] : [])),
        note("توصيل إلى البيت · الطلب داخل المحاكاة فقط"),
        btn("تأكيد الطلب · " + total() + " ر.س", () => {
          s.order = { name: stores[s.restaurant][0], price: total(), start: Date.now() };
          s.food = {};
          s.tabs.food = 1;
          go(null);
          const order = s.order;
          setTimeout(() => {
            if (
              this.ui !== s ||
              s.order !== order ||
              !this.data ||
              !["lock", "call"].includes(document.body.dataset.screen)
            )
              return;
            const n = this.add({
              app: "جوعستيشن",
              icon: "food",
              open: "food",
              text: "وصل طلبك من " + order.name + " إلى البيت",
            });
            this.handlers.onNotice(n);
          }, 27000);
        }),
      ];
    }
    if (detail) {
      const [name, category, image, indices] = stores[s.restaurant];
      $("app-foot").append(btn("عرض السلة · " + total() + " ر.س", () => go("السلة")));
      return [
        photo(image, "wide-pic"),
        box("inline", el("h3", "", name), label(category)),
        box("section-title", "الأكثر طلبًا"),
        ...indices.map(dish),
      ];
    }
    const tab = nav(this, "food", [
      ["المطاعم", "home"],
      ["طلباتي", "list"],
      ["السلة", "bag"],
    ]);
    if (tab === 1) {
      if (!s.order) return [box("nothing", "ما عندك طلبات حالية")];
      const o = s.order,
        stages = ["استلم المطعم الطلب", "جاري التحضير", "المندوب في الطريق", "وصل طلبك"];
      const tracker = box("tracker");
      const tick = () => {
        const k = Math.min(3, Math.floor((Date.now() - o.start) / 9000));
        tracker.replaceChildren(
          ...stages.map((t, i) => box(i <= k ? "passed" : "", mark(i <= k ? "pin" : "clock"), t)),
        );
        if (k < 3 && tracker.isConnected) setTimeout(tick, 1000);
      };
      setTimeout(tick);
      return [dashboard(o.name, o.price + " ر.س", "توصيل إلى البيت"), tracker];
    }
    if (tab === 2)
      return [box("section-title", "سلة الطلب"), btn("مراجعة السلة · " + total() + " ر.س", () => go("السلة"))];
    const f = input("ابحث عن مطعم أو وجبة", "search");
    const cards = stores.map(([name, cat, img, ids], i) => {
      const open = () => {
        if (total() && s.restaurant !== i) {
          this.handlers.toast("أفرغ السلة قبل تغيير المطعم");
          return;
        }
        s.restaurant = i;
        go(name);
      };
      return button(
        "restaurant",
        open,
        photo(img, "wide-pic"),
        box("inline", bold(name), el("b", "", "★ 4." + (8 - i))),
        box("inline", label(cat), label(20 + 5 * i + "–" + (30 + 5 * i) + " دقيقة")),
      );
    });
    let category = 0;
    const results = browse(
      f,
      cards,
      (i, q) =>
        (!category || category - 1 === i) &&
        (stores[i][0] + stores[i][1] + stores[i][3].map((j) => menu[j].text).join(" ")).includes(q),
    );
    return [
      box("address", mark("pin"), "توصيل إلى البيت"),
      f,
      choice(["الكل", "برجر", "سعودي", "صحي"], 0, (i) => {
        category = i;
        f.oninput();
      }),
      results,
    ];
  },
  shop(page) {
    return catalog(this, "shop", page);
  },
  market(page) {
    return catalog(this, "market", page);
  },
  homes(page) {
    return catalog(this, "homes", page);
  },
};
const catalogs = {
  shop: [
    "منتجات مختارة",
    "طلباتي",
    5,
    [
      ["سماعة لاسلكية", 349, "صوت محيطي · لون رملي"],
      ["حقيبة يومية", 179, "جلد نباتي · بني فاتح"],
      ["شاحن متنقل", 99, "سعة ١٠ آلاف ملّي أمبير"],
    ],
  ],
  market: [
    "بالقرب منك",
    "إعلاناتي",
    8,
    [
      ["كرسي خشبي", 220, "العقيق · مستعمل بحالة ممتازة"],
      ["كاميرا كلاسيكية", 650, "الياسمين · مع العدسة"],
      ["دراجة هوائية", 430, "الملقا · مقاس متوسط"],
      ["طاولة قهوة", 180, "الندى · خشب طبيعي"],
    ],
  ],
  homes: [
    "عقارات للإيجار",
    "طلباتي",
    12,
    [
      ["شقة في الملقا", 54000, "٣ غرف · ١٤٠ م² · الرياض"],
      ["فيلا في الياسمين", 118000, "٥ غرف · ٣٢٠ م² · الرياض"],
      ["استوديو العقيق", 32000, "غرفة · ٦٠ م² · الرياض"],
      ["شقة في النخيل", 74000, "٤ غرف · ١٨٠ م² · الرياض"],
    ],
  ],
};
function catalog(p, id, page) {
  const s = p.ui,
    [title, account, offset, items] = catalogs[id],
    shop = id === "shop",
    home = id === "homes";
  const price = (i) => items[i][1].toLocaleString("en-US") + " ر.س" + (home ? " / سنة" : "");
  const go = (t) => p.open(id, t);
  const open = (i) => {
    s[id] = i;
    go(items[i][0]);
  };
  if (page) {
    const i = s[id],
      key = id + i,
      [name, , desc] = items[i];
    return [
      photo(offset + i, "product"),
      box("section-title", name),
      el("h3", "price-tag", price(i)),
      el("p", "", desc),
      btn(
        s.favorites.has(key) ? "♥  إزالة من المفضلة" : "♡  حفظ في المفضلة",
        () => {
          flip(s.favorites, key);
          go(page);
        },
        "text-action",
      ),
      shop
        ? btn("أضف إلى السلة", () => {
            s.bag[i] = (s.bag[i] || 0) + 1;
            s.tabs[id] = 3;
            go(null);
          })
        : btn(
            s.saved.has(key)
              ? home
                ? "إلغاء تذكير المعاينة"
                : "إزالة من المقارنة"
              : home
                ? "ذكّرني بالمعاينة"
                : "أضف للمقارنة",
            () => {
              flip(s.saved, key);
              if (home) {
                p.data.events = p.data.events.filter((e) => e.homeKey !== key);
                if (s.saved.has(key))
                  p.data.events.push({ text: "معاينة " + name, in: 1, at: "5:00 م", homeKey: key });
                p.data.events.sort((a, b) => a.in - b.in);
              }
              go(page);
            },
          ),
      ...(!shop && s.saved.has(key)
        ? [
            note(home ? "أضفنا موعد المعاينة إلى تقويمك." : "قائمة المقارنة"),
            ...(!home
              ? items.flatMap((a, j) =>
                  s.saved.has(id + j) ? [entry(a[0], price(j), () => open(j), photo(offset + j))] : [],
                )
              : []),
          ]
        : []),
    ];
  }
  const tab = nav(p, id, [
    ["تصفح", "home"],
    ["المفضلة", "heart"],
    [account, "list"],
    ...(shop ? [["السلة", "bag"]] : []),
  ]);
  if (tab === 2)
    return [
      box("section-title", account),
      ...news(p, id),
      record(p, id, p.data[id]),
      note(
        shop ? "الاسترجاع والدفع داخل المتجر فقط" : home ? "العقد إلكتروني بعد المعاينة" : "رمز الدخول لك وحدك",
      ),
    ];
  if (tab === 3) {
    const selected = items.flatMap((a, i) =>
      s.bag[i]
        ? [
            entry(
              a[0],
              price(i) + " × " + s.bag[i],
              () => {
                s.bag[i]--;
                go(null);
              },
              photo(offset + i),
              "− حذف",
            ),
          ]
        : [],
    );
    return [
      box("section-title", "سلة التسوق"),
      ...(selected.length
        ? [
            ...selected,
            note("الإجمالي  " + money(items.reduce((n, a, i) => n + (s.bag[i] || 0) * a[1], 0))),
            label("سلة تجريبية، لا يوجد دفع حقيقي"),
          ]
        : [box("nothing", "السلة فارغة")]),
    ];
  }
  const f = input(home ? "ابحث بالحي أو نوع السكن" : "بحث", "search");
  const cards = items.map(([name, , desc], i) =>
    button(
      "product-tile",
      () => open(i),
      photo(offset + i),
      bold(name),
      label(desc),
      el("b", "price-tag", price(i)),
    ),
  );
  const area = browse(f, cards, (i, q) => (!tab || s.favorites.has(id + i)) && items[i].join(" ").includes(q));
  area.classList.add("catalog", id);
  return [
    ...(!tab
      ? [
          entry(
            account,
            p.updates.get(id)?.text || p.data[id],
            () => {
              s.tabs[id] = 2;
              go(null);
            },
            mark("list"),
          ),
        ]
      : []),
    f,
    box("section-title", tab ? "المفضلة" : title),
    area,
  ];
}
