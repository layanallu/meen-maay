import { setupMedia, chatTitle, attachments, portrait, parts } from "./memories.js";
import { session, inbox, interiors } from "./interiors.js";
import { installSystem, motion } from "./system.js";
// The phone around the call: home screen, recent apps, messages and small working apps.

import { apps } from "./apps.js";
import { hour, moment, stamp } from "./dates.js";
import { $, button, el, icon, initial, px, py, inPhone } from "./kit.js";

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const clock = () => hour(new Date());

// Chats show the sender with a small app badge. Everything else shows the app itself.
export function noticeIcon({ app, icon: name, open }) {
  if (open !== "chats") return icon(name);
  const box = el("span", "sender", portrait(app), icon(name));
  return box;
}

const APPS = {
  dialer: { title: "الهاتف", icon: "phone" },
  messages: { title: "الرسائل", icon: "msg" },
  chats: { title: "WhatsDown", icon: "chat" },
  files: { title: "الملفات", icon: "files" },
  bank: { title: "بنك الديرة", icon: "bank" },
  linkedout: { title: "LinkedOut", icon: "brief" },
  calendar: { title: "التقويم", icon: "calendar" },
  photos: { title: "الصور", icon: "photos" },
  notes: { title: "الملاحظات", icon: "note" },
  calculator: { title: "الحاسبة", icon: "calc" },
  settings: { title: "الإعدادات", icon: "gear" },
  alarm: { title: "المنبه", icon: "clock" },
  food: { title: "جوعستيشن", icon: "food" },
  mail: { title: "البريد", icon: "mail" },
  maps: { title: "الخرائط", icon: "map" },
  tips: { title: "التلميحات", icon: "tips" },
  tokens: { title: "التوكنز", icon: "tokens" },
  agents: { title: "الكواليس", icon: "agents" },
  telecom: { title: "وصل", icon: "signal" },
  shop: { title: "متجر هبّة", icon: "bag" },
  market: { title: "سوق الحي", icon: "tag" },
  homes: { title: "دار سكن", icon: "home" },
};
const PAGES = [
  [
    "photos",
    "calendar",
    "alarm",
    "notes",
    "bank",
    "telecom",
    "mail",
    "maps",
    "food",
    "calculator",
    "linkedout",
    "settings",
  ],
  ["tips", "shop", "market", "homes", "agents", "tokens"],
];
const DOCK = ["dialer", "messages", "chats", "files"];

export class Phone {
  constructor(handlers) {
    this.handlers = handlers;
    this.data = null;
    this.view = null;
    $("app-back").addEventListener("click", () => (this.thread ? this.open(this.view) : this.home()));
    $("pill").addEventListener("click", () => {
      this.close();
      this.handlers.onReturn();
    });
    this.appNames = Object.entries(APPS).map(([id, a]) => [id, a.title]);
    installSystem(this);
  }

  load(data) {
    // Turn "minutes ago" into the words an inbox would use right now.
    const date = (item) => {
      item.when = moment(item);
      item.at = stamp(item.when);
    };
    [...data.threads, ...data.chats].forEach((thread) => thread.messages.forEach(date));
    [...data.mail, ...data.recents].forEach(date);
    data.transactions.forEach((item) => {
      item.at = stamp(moment(item), true);
    });
    this.data = data;
    this.ui = session();
    setupMedia(this);
    this.frozen = false;
    clearInterval(this.alarmWatch);
    let previousMinute;
    const checkTime = () => {
      if (this.data !== data) {
        clearInterval(this.alarmWatch);
        return;
      }
      const d = new Date(),
        hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
      if (previousMinute === hm) return;
      const started = previousMinute !== undefined;
      previousMinute = hm;
      const clockTile = $("home").querySelector('[data-id="alarm"] .app-icon');
      if (clockTile) clockTile.replaceWith(icon("clock"));
      if (!started || !["call", "lock"].includes(document.body.dataset.screen)) return;
      const matches = data.alarms.filter((a) => a.on && a.time.padStart(5, "0") === hm);
      if (matches.length) {
        const n = this.add({
          app: "المنبه",
          icon: "clock",
          open: "alarm",
          text: hm + " · " + matches.map((a) => a.label || "منبه").join("، "),
        });
        this.handlers.onNotice(n);
      }
    };
    checkTime();
    this.alarmWatch = setInterval(checkTime, 2000);
    this.drafts = new Map();
    this.pageIndex = 0;
    this.calcState = null;
    this.positions = new Map();
    ["month", "picked", "place", "order", "cart", "liked"].forEach((key) => {
      this[key] = undefined;
    });
    this.notices = [];
    this.unread = new Set();
    this.tip = this.tipNotice = null;
    this.updates = new Map(); // App name to what a message changed in it
    this.fresh = new Set(); // Apps with a change the player has not looked at
    this.recent = new Map();
    this.note = data.note;
    this.close();
  }

  // Notifications that arrived before the player picked up the phone.
  restore(notice, at) {
    notice.at = at;
    this.notices.unshift(notice);
    if (notice.open !== "chats") return;
    this.unread.add(notice.app);
    const { messages } = this.data.chats.find((c) => c.from === notice.app);
    if (!messages.some((m) => m.text === notice.text)) messages.push({ at, text: notice.text });
  }

  // Adds a notification to the home widget, and to its conversation when it has one.
  add({ app, icon: name, text, open, update }) {
    const notice = { app, icon: name, text, open: open || "page", at: "الآن" };
    this.notices.unshift(notice);
    const key = { messages: "threads", chats: "chats" }[open];
    if (key) {
      let thread = this.data[key].find((t) => t.from === app);
      if (!thread) thread = { from: app, icon: name, messages: [], people: [] };
      const message = { at: clock(), text };
      if (key === "threads" && text.startsWith("الموقع:")) {
        const address = text.slice(7).trim();
        let i = this.data.places.findIndex((a) => a.note === address);
        if (i < 0) i = this.data.places.push({ text: "موقع الموعد", note: address, x: 68, y: 80 }) - 1;
        message.location = i;
      }
      thread.messages.push(message);
      this.data[key] = [thread, ...this.data[key].filter((t) => t !== thread)];
      this.unread.add(app);
    }
    if (update) {
      this.updates.set(update.app, { ...update, from: app, at: clock() });
      if (this.view !== update.app) this.fresh.add(update.app);
      // Someone looking at the app sees the change happen, unless they are typing in it.
      else if (!$("app").contains(document.activeElement?.closest("input,textarea"))) this.open(this.view, this.thread);
    }
    if (this.view === "home") this.badges();
    else if (this.view === open && key) this.open(open, this.thread);
    this.refreshSheet();
    return notice;
  }

  // The tips app speaks for the server: where the player stands in the queue, or that no calls come today.
  // One notification that changes its words, instead of a pile of them.
  tell(state) {
    this.tip = state;
    this.notices = this.notices.filter((n) => n !== this.tipNotice);
    this.tipNotice = null;
    if (state) {
      this.tipNotice = this.add({ app: "التلميحات", icon: "tips", text: state.text, open: "tips" });
      if (this.view !== "tips") this.fresh.add("tips");
    } else this.fresh.delete("tips");
    if (this.view === "home") this.badges();
    if (this.view === "tips") this.open("tips");
    return this.tipNotice;
  }

  // A family message in the middle of the call: ordinary life, and a real test of focus.
  interrupt() {
    const { from, text } = this.data.interruption;
    return this.add({ app: from, icon: "chat", text, open: "chats" });
  }

  show(view) {
    this.closeSheet();
    this.view = view;
    const onHome = ["home", "recents", "center"].includes(view);
    document.body.dataset.layer = onHome ? view : "app";
    $("home").hidden = !onHome;
    $("app").hidden = onHome;
    $("pill").hidden = !this.handlers.inCall();
  }

  close() {
    this.closeSheet();
    this.view = null;
    this.thread = null;
    delete document.body.dataset.layer;
    $("home").hidden = $("app").hidden = $("pill").hidden = true;
  }

  unreadIn(name) {
    const list = { messages: this.data.threads, chats: this.data.chats }[name] || [];
    return list.filter((t) => this.unread.has(t.from)).length;
  }

  appButton(name, label = true) {
    const { title, icon: symbol } = APPS[name];
    const node = button(
      "app",
      (event) => {
        const box = event.currentTarget.getBoundingClientRect();
        const frame = $("phone").getBoundingClientRect();
        $("app").style.transformOrigin =
          `${inPhone(box.left + box.width / 2 - frame.left)}px ${inPhone(box.top + box.height / 2 - frame.top)}px`;
        if (name === "chats" && this.unreadIn(name)) this.ui.tabs.chats = 0;
        this.open(name);
      },
      icon(symbol),
    );
    node.dataset.id = name;
    if (label) node.append(el("span", "", title));
    else node.setAttribute("aria-label", title);
    this.badge(node);
    return node;
  }

  badge(node) {
    const name = node.dataset.id;
    const count = name === "mail"
        ? this.data.mail.filter((m) => !m.read).length
        : this.unreadIn(name) + Number(this.fresh.has(name));
    node.querySelector(".badge")?.remove();
    if (count) node.append(el("b", "badge", String(count)));
  }

  badges() {
    $("home")
      .querySelectorAll(".app")
      .forEach((node) => this.badge(node));
  }

  home(animate = true) {
    const previous = this.view;
    this.keepRecent();
    const preview = this.recent.get(previous)?.preview;
    if (preview && animate) {
      const ghost = preview.cloneNode(true);
      ghost.classList.add("closing");
      ghost.inert = true;
      ghost.style.transformOrigin = $("app").style.transformOrigin;
      $("phone").append(ghost);
      motion(
        ghost,
        [
          { opacity: 1, transform: "scale(1)" },
          { opacity: 0, transform: "scale(.13)", borderRadius: "90px" },
        ],
        255,
      );
      setTimeout(() => ghost.remove(), 250);
    }
    this.thread = null;
    this.show("home");
    const home = $("home");
    home.className = "layer home still";
    const now = new Date();
    const date = now.toLocaleDateString("ar-SA-u-ca-gregory-nu-latn", { weekday: "long" });
    const event = this.data.events.find((e) => e.in >= 0);
    const calendar = button(
      "tile-widget agenda",
      () => this.open("calendar"),
      el("b", "", date),
      el("strong", "", String(now.getDate())),
      el("span", "one-line", event?.text || "ما فيه مواعيد"),
      el(
        "small",
        "",
        event
          ? (event.in === 1 ? "بكرة" : event.in === 0 ? "اليوم" : "بعد " + event.in + " أيام") + "، " + event.at
          : "",
      ),
    );
    const [title, ...lines] = this.note.split("\n");
    const note = button(
      "tile-widget memo",
      () => this.open("notes"),
      el("b", "", icon("note"), "الملاحظات"),
      el("strong", "one-line", title || "ملاحظة جديدة"),
      el("span", "", lines.join("\n")),
    );
    const pager = el("div", "pager");
    const dots = el("div", "dots");
    PAGES.forEach((names, i) => {
      const page = el("div", "spring-page");
      if (!i) page.append(el("div", "widgets", calendar, note));
      page.append(el("div", "grid", ...names.map((n) => this.appButton(n))));
      pager.append(page);
      const dot = button("", () => pager.scrollTo({ left: -i * pager.clientWidth, behavior: "smooth" }));
      dot.setAttribute("aria-label", "صفحة " + (i + 1));
      dots.append(dot);
    });
    const update = () => {
      this.pageIndex = Math.round(Math.abs(pager.scrollLeft) / pager.clientWidth) || 0;
      [...dots.children].forEach((dot, i) => dot.classList.toggle("current", i === this.pageIndex));
    };
    const find = button("spot", this.search, "بحث");
    home.replaceChildren(
      pager,
      el("div", "page-tools", dots, find),
      el("div", "dock glass", ...DOCK.map((n) => this.appButton(n, false))),
    );
    pager.scrollLeft = -this.pageIndex * pager.clientWidth;
    pager.onscroll = update;
    update();
    // Native paging on touch, drag-to-snap on desktop.
    let start;
    pager.onpointerdown = (e) => {
      if (e.pointerType === "mouse") start = { x: px(e), y: py(e), left: pager.scrollLeft };
    };
    pager.onpointermove = (e) => {
      if (!start || !e.buttons) return;
      const dx = px(e) - start.x;
      if (Math.abs(dx) < 8) return;
      pager.setPointerCapture(e.pointerId);
      pager.style.scrollSnapType = "none";
      pager.scrollLeft = start.left - dx;
    };
    pager.onpointerup = pager.onpointercancel = (e) => {
      if (!start) return;
      const dx = px(e) - start.x;
      if (pager.hasPointerCapture(e.pointerId)) {
        const target = start.left - (Math.abs(dx) > 50 ? Math.sign(dx) * pager.clientWidth : 0);
        pager.style.scrollSnapType = "";
        pager.scrollTo({ left: target, behavior: "smooth" });
      }
      start = null;
    };
    if (animate && previous)
      motion(home, [
        { scale: 0.93, opacity: 0.5 },
        { scale: 1, opacity: 1 },
      ]);
  }

  keepRecent() {
    if (!APPS[this.view]) return;
    this.positions.set(this.view, $("app-body").scrollTop);
    this.remember(this.view, this.thread, $("app").cloneNode(true));
  }

  // Puts an app among the open ones without showing it first.
  background(name, thread = null) {
    const shell = $("app").cloneNode(true);
    shell.dataset.app = name;
    shell.dataset.thread = thread ? "1" : "";
    shell.querySelector("#app-title").textContent = thread || APPS[name].title;
    this.renderingPreview = true;
    try {
      shell.querySelector("#app-body").replaceChildren(...this[name](thread));
    } finally {
      this.renderingPreview = false;
    }
    shell.querySelector("#app-foot").replaceChildren();
    shell.hidden = false;
    this.remember(name, thread, shell);
  }

  remember(name, thread, node) {
    node.querySelectorAll("[id]").forEach((child) => child.removeAttribute("id"));
    node.removeAttribute("id");
    node.removeAttribute("style");
    node.inert = true;
    this.recent.delete(name);
    this.recent.set(name, { preview: node, thread });
  }

  // Slides up by itself when a caller asks for something the phone holds.
  offer(name) {
    this.keepRecent();
    if (!this.recent.has("chats")) this.background("chats");
    const [first, second] = name === "bank" ? ["files", "bank"] : ["bank", "files"];
    [first, second].forEach((app) =>
      this.background(app, app === "files" ? this.data.files[0].name : "بيانات الحساب"),
    );
    this.view = null;
    this.recents(true);
  }

  recents(offered = false) {
    this.keepRecent();
    this.thread = null;
    this.show("recents");
    const cards = [...this.recent].reverse().map(([name, { preview, thread }]) => {
      const card = button(
        "recent",
        () => {
          if (!card.dataset.moved) {
            this.open(name, thread);
            $("app-body").scrollTop = this.positions.get(name) ?? $("app-body").scrollTop;
          }
          delete card.dataset.moved;
        },
        el("span", "recent-title", icon(APPS[name].icon), APPS[name].title),
        el("span", "recent-shot", preview),
      );
      this.makeFlickable(card, name);
      return card;
    });
    $("home").className = `layer recents${offered ? " offered" : ""}`;
    $("home").replaceChildren(...(cards.length ? cards : [el("p", "empty", "ما فيه تطبيقات مفتوحة")]));
    $("home").scrollLeft = 0;
  }

  // The card follows the finger. Let go high enough and it flies away.
  makeFlickable(card, name) {
    let from = null,
      x,
      offset,
      horizontal;
    card.addEventListener("pointerdown", (event) => {
      from = py(event);
      x = px(event);
      offset = $("home").scrollLeft;
      horizontal = false;
      delete card.dataset.moved;
      card.style.transition = "none";
    });
    card.addEventListener("pointermove", (event) => {
      if (from === null) return;
      const dx = px(event) - x;
      if (
        event.pointerType === "mouse" &&
        (horizontal || Math.abs(dx) > Math.max(10, Math.abs(py(event) - from)))
      ) {
        horizontal = true;
        card.dataset.moved = "1";
        card.setPointerCapture(event.pointerId);
        $("home").style.scrollSnapType = "none";
        $("home").scrollLeft = offset - dx;
        return;
      }
      const moved = Math.min(0, py(event) - from);
      if (moved < -8) {
        card.dataset.moved = "1";
        if (!card.hasPointerCapture(event.pointerId)) card.setPointerCapture(event.pointerId);
      }
      card.style.transform = `translateY(${moved}px)`;
    });
    const release = (event) => {
      if (from === null) return;
      const moved = py(event) - from;
      from = null;
      card.style.transition = "";
      if (horizontal) {
        const dx = px(event) - x;
        $("home").style.scrollSnapType = "";
        $("home").scrollTo({
          left: offset - (Math.abs(dx) > 50 ? Math.sign(dx) * (card.offsetWidth + 16) : 0),
          behavior: "smooth",
        });
        card.style.transform = "";
        return;
      }
      if (event.type === "pointerup" && moved < -90) {
        card.style.transform = "translateY(-130%)";
        this.recent.delete(name);
        setTimeout(() => {
          card.remove();
          if (this.view === "recents" && !$("home").querySelector(".recent")) this.home();
        }, 260);
      } else {
        card.style.transform = "";
      }
    };
    card.addEventListener("pointerup", release);
    card.addEventListener("pointercancel", release);
  }

  noticeCard(n) {
    return button(
      "notice glass",
      () => this.follow(n),
      noticeIcon(n),
      el("div", "", el("p", "from", el("span", "", n.app), el("time", "", n.at)), el("p", "body", n.text)),
    );
  }

  dismiss(n) {
    this.notices = this.notices.filter((item) => item !== n);
  }

  follow(notice) {
    this.dismiss(notice);
    $("app").style.transformOrigin = "50% 0";
    this.page = () => [el("div", "joke", icon(notice.icon), el("h3", "", notice.app), el("p", "", notice.text))];
    APPS.page = { title: notice.app, icon: notice.icon };
    if (notice.open)
      this.ui.tabs[notice.open] =
        { market: 2, shop: 2, homes: 2, linkedout: 1 }[notice.open] ??
        (notice.open === "food" && this.ui.order ? 1 : 0);
    this.open(notice.open || "page", ["messages", "chats"].includes(notice.open) ? notice.app : null);
  }

  open(name, thread = null) {
    $("app")
      .querySelectorAll(".contact-sheet,.lightbox")
      .forEach((n) => n.remove());
    const same = this.view === name;
    const prior = this.thread;
    const y = $("app-body").scrollTop;
    if (!same && APPS[this.view]) this.keepRecent();
    if (thread && ["messages", "chats"].includes(name)) {
      this.notices = this.notices.filter((n) => n.open !== name || n.app !== thread);
    }
    if (same && !prior && thread) this.listY = y;
    if (!same && this.view !== "home") $("app").style.transformOrigin = "50% 48%";
    this.thread = thread;
    this.fresh.delete(name);
    this.show(name);
    this.handlers.onOpen(name);
    $("app").dataset.app = name;
    $("app").dataset.thread = thread ? "1" : "";
    $("app").classList.toggle("still", same);
    $("app-title").textContent = thread || APPS[name].title;
    if (
      !thread &&
      [
        "bank",
        "telecom",
        "linkedout",
        "shop",
        "homes",
        "market",
        "food",
        "agents",
        "tokens",
        "tips",
        "maps",
        "chats",
      ].includes(name)
    ) {
      $("app-title").prepend(icon(APPS[name].icon));
    }
    $("app-foot").replaceChildren();
    const body = $("app-body");
    body.replaceChildren(...this[name](thread));
    if (!thread && ["mail", "dialer", "files"].includes(name)) {
      const field = Object.assign(el("input", "find"), { placeholder: "بحث", type: "search" });
      const entries = [...body.children];
      const empty = el("p", "empty", "ما فيه نتائج");
      empty.hidden = true;
      body.append(empty);
      field.oninput = () => {
        entries.forEach(
          (row) => (row.hidden = !row.textContent.toLowerCase().includes(field.value.trim().toLowerCase())),
        );
        empty.hidden = entries.some((row) => !row.hidden);
      };
      body.prepend(field);
    }
    if (thread && name === "chats")
      chatTitle(
        this,
        this.data.chats.find((t) => t.from === thread),
      );
    else if (thread && name === "messages") {
      const avatar = el("span", "avatar", initial(thread));
      $("app-title").prepend(avatar);
    }
    body.scrollTop =
      thread && ["messages", "chats"].includes(name)
        ? body.scrollHeight
        : same && prior === thread
          ? y
          : same && !thread
            ? this.listY || 0
            : 0;
    if (same && prior !== thread)
      motion(
        body,
        [
          { translate: thread ? "-50%" : "38%", opacity: 0.2 },
          { translate: "0 0", opacity: 1 },
        ],
        270,
      );
    if (!same)
      motion(
        $("app"),
        [
          { transform: "scale(.14)", opacity: 0.3, borderRadius: "90px" },
          { transform: "scale(1)", opacity: 1, borderRadius: "0px" },
        ],
        380,
      );
  }

  // --- Conversations ---

  messages(thread) {
    if (thread) $("app-foot").append(el("p", "note", "ما تقدر ترد على هذا المرسل."));
    return inbox(this, "messages", this.data.threads, thread);
  }

  chats(thread) {
    if (thread) {
      const input = Object.assign(el("input"), { placeholder: "رسالة", maxLength: 200, autocomplete: "off" });
      input.value = this.drafts.get(thread) || "";
      input.oninput = () => this.drafts.set(thread, input.value);
      input.setAttribute("aria-label", "رسالة");
      const send = Object.assign(el("button"), { innerHTML: '<svg><use href="#i-send"/></svg>' });
      send.setAttribute("aria-label", "إرسال");
      const form = el("form", "composer", input, send);
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (input.value.trim()) this.send(thread, input.value.trim());
      });
      $("app-foot").append(form);
      attachments(this, thread, form);
    }
    return inbox(this, "chats", this.data.chats, thread);
  }

  // Replies are scripted and stay on this device. Nothing typed here reaches the server.
  async send(from, text, media = null) {
    const data = this.data;
    this.drafts.delete(from);
    const chat = data.chats.find((c) => c.from === from);
    chat.messages.push({ at: clock(), text, media, me: true, reply: this.ui.quote[from] });
    delete this.ui.quote[from];
    data.chats = [chat, ...data.chats.filter((t) => t !== chat)];
    this.open("chats", from);
    $("app-foot").querySelector("input").focus();
    const answer = chat.replies?.shift();
    if (!answer) return;
    await wait(1100);
    if (this.data === data && this.view === "chats" && this.thread === from) {
      const typing = $("app-title").querySelector("small");
      if (typing) typing.textContent = parts(chat, { text: answer }).sender + " يكتب الآن…";
      $("app-body").append(el("div", "bubble-row", el("p", "bubble typing-dots", el("i"), el("i"), el("i"))));
      $("app-body").scrollTop = $("app-body").scrollHeight;
    }
    await wait(1000 + answer.length * 45);
    if (this.data !== data || (!this.view && !document.body.matches("[data-screen=call]"))) return;
    if (this.data === data && this.view === "chats" && this.thread === from) {
      const draft = $("app-foot").querySelector("input").value;
      chat.messages.push({ at: clock(), text: answer });
      this.open("chats", from);
      const input = $("app-foot").querySelector("input");
      input.value = draft;
      input.focus();
    } else {
      this.handlers.onNotice(this.add({ app: from, icon: "chat", text: answer, open: "chats" }));
    }
  }

  // --- Evidence apps ---

  copyRow(label, value) {
    return button(
      "copy-row",
      async () => {
        try {
          await navigator.clipboard.writeText(value.replaceAll(" ", ""));
          this.handlers.toast("انتسخ");
        } catch {
          this.handlers.toast("حدّد الرقم للنسخ");
        }
      },
      el("span", "", label),
      el("b", "", value),
      el("i", "", "نسخ"),
    );
  }

  // An invented card, not a copy of any official document.
  idFile() {
    const { name, id, born, expires } = this.data.identity;
    const portrait = el("span", "portrait");
    portrait.innerHTML = '<svg><use href="#i-user"/></svg>';
    return [
      el(
        "div",
        "id-card",
        el("div", "id-head", el("b", "", "بطاقة شخصية"), el("span", "ltr", "1 / 1")),
        el(
          "div",
          "id-main",
          portrait,
          el(
            "div",
            "",
            el("h3", "", name),
            el(
              "dl",
              "",
              el("dt", "", "الرقم"),
              el("dd", "", id),
              el("dt", "", "الميلاد"),
              el("dd", "", born),
              el("dt", "", "الانتهاء"),
              el("dd", "", expires),
            ),
          ),
        ),
      ),
      this.copyRow("رقم الهوية", id),
    ];
  }

  notes() {
    const area = Object.assign(el("textarea", "note-page"), { value: this.note });
    area.setAttribute("aria-label", "ملاحظة");
    area.addEventListener("input", () => {
      this.note = area.value;
    });
    return [area];
  }

  calculator() {
    const screen = el("output", "calc-screen", "0");
    let { current, stored, operation, fresh } = this.calcState || {
      current: "0",
      stored: null,
      operation: null,
      fresh: true,
    };
    const run = { "+": (a, b) => a + b, "−": (a, b) => a - b, "×": (a, b) => a * b, "÷": (a, b) => a / b };
    const print = (value) => {
      screen.textContent = Number.isFinite(Number(value)) ? value : "خطأ";
    };
    const press = (key) => {
      if (/[\d.]/.test(key)) {
        if (key === "." && !fresh && current.includes(".")) return;
        current = fresh ? (key === "." ? "0." : key) : (current + key).slice(0, 10);
        fresh = false;
      } else if (key === "C") {
        [current, stored, operation, fresh] = ["0", null, null, true];
      } else if (key === "±") {
        current = String(-Number(current));
      } else if (key === "%") {
        current = String(Number(current) / 100);
      } else {
        if (operation && !fresh) current = String(Number(run[operation](stored, Number(current)).toPrecision(9)));
        stored = Number(current);
        operation = key === "=" ? null : key;
        fresh = true;
      }
      this.calcState = { current, stored, operation, fresh };
      print(current);
    };
    print(current);
    const keys = ["C", "±", "%", "÷", "7", "8", "9", "×", "4", "5", "6", "−", "1", "2", "3", "+", "0", ".", "="];
    return [
      el(
        "div",
        "calc",
        screen,
        ...keys.map((key) =>
          button(/[÷×−+=]/.test(key) ? "op" : key === "0" ? "zero" : "", () => press(key), key),
        ),
      ),
    ];
  }
}

Object.assign(Phone.prototype, apps, interiors);
