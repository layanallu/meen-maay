import { $, button, el, initial, px, py } from "./kit.js";
import { daysAhead, dayName } from "./dates.js";
import { PHOTOS, drawing } from "./photos.js";
const moments = [
  "coffee",
  "coffee_top",
  "table",
  "parking",
  "sunset",
  "cat",
  "dress",
  "car",
  "campfire",
  "meal",
  "palms",
  "dunes",
  "flowers",
  "rain",
  "breakfast",
  "night",
];
const titles = {
  palms: "بين النخيل",
  dunes: "طريق البر",
  flowers: "ورد للبيت",
  rain: "مطر الرياض",
  breakfast: "فطور السبت",
  night: "الرياض بالليل",
};
const title = (k) => titles[k] || PHOTOS[k]?.[0] || k;
const div = (cls, ...items) => el("div", cls, ...items);
const groupNames = {
  "البنات 🤍": ["نوف", "ريم"],
  "قروب الدوام": ["مشعل", "هيا"],
  "استراحة الخميس": ["بدر", "سعود"],
  "العائلة الكريمة": ["خالي", "ندى", "أمي"],
};
const badges = {
  أمي: 12,
  ريم: 0,
  "البنات 🤍": 2,
  "استراحة الخميس": 8,
  "قروب الدوام": 15,
  "العائلة الكريمة": 10,
  بدر: 11,
  "خياطة أم سعد": 6,
  "حلاق الحي": 3,
  هيا: 13,
  مشعل: 1,
  سعود: 4,
  ندى: 5,
  نوف: 14,
  خالي: 9,
};
export function tile(k) {
  const idx = moments.indexOf(k),
    photo = div("moment");
  if (idx === -1) {
    photo.innerHTML = drawing(k);
    return photo;
  }
  photo.style.backgroundPosition = ((idx % 4) * 100) / 3 + "% " + (Math.floor(idx / 4) * 100) / 3 + "%";
  return photo;
}
export function portrait(name) {
  const node = badges[name] === undefined ? div("avatar", initial(name)) : tile(moments[badges[name]]);
  node.classList.add("contact-pic");
  return node;
}
export function setupMedia(p) {
  p.media = {
    all: [
      ...new Set([
        ...p.data.photos,
        "palms",
        "night",
        "flowers",
        "rain",
        "breakfast",
        "dunes",
        "meal",
        "coffee_top",
        "sunset",
      ]),
    ],
    hearts: new Set(),
    mode: 0,
    query: "",
    columns: 3,
  };
  for (const t of p.data.chats) {
    t.people = groupNames[t.from] || [];
    const image = {
      "البنات 🤍": "table",
      "استراحة الخميس": "campfire",
      "العائلة الكريمة": "flowers",
      "قروب الدوام": "night",
    }[t.from];
    if (image && t.messages.length > 3) t.messages[1].media = image;
  }
}
function named(label, run, ...nodes) {
  const b = button("", run, ...nodes);
  b.setAttribute("aria-label", label);
  return b;
}
export function gallery(caption) {
  const s = this.media,
    foot = $("app-foot");
  if (!caption) {
    const grid = div("roll"),
      count = el("small", "photo-count");
    const field = Object.assign(el("input", "find"), {
      placeholder: "بحث في الصور",
      type: "search",
      value: s.query,
    });
    const chips = div("roll-tabs");
    const draw = () => {
      s.visible = s.all.filter(
        (k) =>
          (!s.mode ||
            (s.mode === 1 && s.hearts.has(k)) ||
            (s.mode === 2 && ["nested", "screenshot"].includes(k))) &&
          title(k).includes(s.query),
      );
      grid.style.setProperty("--cols", s.columns);
      grid.replaceChildren(
        ...s.visible.map((k) => {
          const b = named(title(k), () => this.open("photos", title(k)), tile(k));
          if (s.hearts.has(k)) b.append(el("span", "", "♥"));
          return b;
        }),
      );
      count.textContent = s.visible.length
        ? s.visible.length + " صورة"
        : s.mode === 1
          ? "اضغط القلب داخل الصورة لإضافتها هنا"
          : "لا توجد صور مطابقة";
      [...chips.children].forEach((b, i) => b.classList.toggle("selected", s.mode === i));
    };
    field.oninput = () => {
      s.query = field.value.trim();
      draw();
    };
    ["المكتبة", "المفضلة", "لقطات الشاشة"].forEach((t, i) =>
      chips.append(
        button(
          "",
          () => {
            s.mode = i;
            field.value = s.query = "";
            draw();
          },
          t,
        ),
      ),
    );
    const size = named(
      "حجم المصغرات",
      () => {
        s.columns = s.columns === 3 ? 2 : s.columns === 2 ? 4 : 3;
        draw();
      },
      "▦",
    );
    draw();
    foot.append(chips);
    return [div("photo-search", field, size), grid, count];
  }
  const k = s.all.find((key) => title(key) === caption) || s.all[0];
  const list = s.visible?.includes(k) ? s.visible : s.all;
  const index = list.indexOf(k),
    day = dayName(daysAhead(-s.all.indexOf(k) * 2 - 1));
  const image = tile(k),
    stage = div("viewer", image),
    info = div("photo-meta", el("b", "", day), el("small", "", caption));
  const strip = div("filmstrip");
  let active;
  for (const key of list) {
    const thumb = named(title(key), () => this.open("photos", title(key)), tile(key));
    if (key === k) {
      active = thumb;
      thumb.className = "selected";
    }
    strip.append(thumb);
  }
  requestAnimationFrame(() => active?.scrollIntoView({ inline: "center", block: "nearest" }));
  const step = (d) => {
    if (list.length < 2) return;
    this.open("photos", title(list[(index + d + list.length) % list.length]));
  };
  let scale = 1,
    x = 0,
    y = 0,
    origin,
    dist,
    tapAt = 0;
  const points = new Map();
  const draw = () => {
    const limit = Math.max(0, ((scale - 1) * image.clientWidth) / 2);
    x = Math.max(-limit, Math.min(limit, x));
    y = Math.max(-limit, Math.min(limit, y));
    image.style.transform = "translate(" + x + "px," + y + "px) scale(" + scale + ")";
  };
  const distance = () => {
    const [a, b] = [...points.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  const zoom = () => {
    scale = scale > 1 ? 1 : 2.2;
    x = y = 0;
    draw();
  };
  stage.onpointerdown = (e) => {
    stage.setPointerCapture(e.pointerId);
    points.set(e.pointerId, { x: px(e), y: py(e) });
    origin = { x: px(e), y: py(e), left: x, top: y };
    image.style.transition = "none";
    if (points.size === 2) {
      dist = distance() / scale;
      origin = null;
    }
  };
  stage.onpointermove = (e) => {
    if (!points.has(e.pointerId)) return;
    points.set(e.pointerId, { x: px(e), y: py(e) });
    if (points.size === 2) {
      scale = Math.max(1, Math.min(4, distance() / (dist || 1)));
      draw();
      return;
    }
    if (!origin) return;
    const dx = px(e) - origin.x,
      dy = py(e) - origin.y;
    if (scale > 1) {
      x = origin.left + dx;
      y = origin.top + dy;
      draw();
    } else image.style.transform = "translate(" + dx + "px," + Math.max(0, dy * 0.4) + "px)";
  };
  stage.onpointercancel = () => {
    points.clear();
    origin = null;
    draw();
  };
  stage.onpointerup = (e) => {
    points.delete(e.pointerId);
    if (!origin) return;
    const dx = px(e) - origin.x,
      dy = py(e) - origin.y;
    origin = null;
    image.style.transition = "transform .22s";
    if (scale === 1 && Math.abs(dx) > 55 && Math.abs(dx) > Math.abs(dy)) step(dx > 0 ? 1 : -1);
    else if (scale === 1 && dy > 72) this.open("photos");
    else if (Math.hypot(dx, dy) < 8) {
      if (Date.now() - tapAt < 330) zoom();
      tapAt = Date.now();
    }
    draw();
  };
  const heart = named("تفضيل", () => {
    if (!s.hearts.delete(k)) s.hearts.add(k);
    paint();
  });
  function paint() {
    heart.textContent = s.hearts.has(k) ? "♥" : "♡";
    heart.setAttribute("aria-pressed", String(s.hearts.has(k)));
  }
  paint();
  foot.append(
    strip,
    div(
      "viewer-actions",
      named("السابقة", () => step(-1), "❯"),
      heart,
      named("تكبير وتصغير", zoom, "⊕"),
      named("التالية", () => step(1), "❮"),
    ),
  );
  return [info, stage, div("count-label", index + 1 + " من " + list.length)];
}
export function parts(t, m) {
  const sender = t.people.find((n) => m.text.startsWith(n + ":"));
  return {
    sender: m.me ? "أنت" : sender || t.from,
    body: sender ? m.text.slice(sender.length + 1).trim() : m.text,
  };
}
export function chatTitle(p, t) {
  const head = $("app-title"),
    people = t.people;
  const open = () => {
    const content = div("contact-sheet"),
      done = button("", () => content.remove(), "تم");

    content.append(
      done,
      portrait(t.from),
      el("h3", "", t.from),
      el("small", "", people.length ? "مجموعة · " + (people.length + 1) + " مشاركين" : "معلومات جهة الاتصال"),
    );
    if (people.length) for (const name of [...people, "أنت"]) content.append(div("member", portrait(name), name));
    const media = t.messages.filter((m) => m.media);
    if (media.length) {
      content.append(
        el("h4", "", "الوسائط"),
        div("shared", ...media.map((m) => button("", () => lightbox(m.media), tile(m.media)))),
      );
    }
    $("app").append(content);
  };
  head.replaceChildren(
    button(
      "contact-title",
      open,
      portrait(t.from),
      div(
        "",
        el("b", "", t.from),
        el("small", "", people.length ? [...people, "أنت"].join("، ") : "اضغط لعرض المعلومات"),
      ),
    ),
  );
}
export function lightbox(k) {
  const b = named("إغلاق الصورة", () => b.remove(), tile(k), el("span", "", "إغلاق"));
  b.className = "lightbox";
  $("app").append(b);
}
export function attachments(p, t, form) {
  const picker = div("picker"),
    emoji = div("emoji-picker");
  picker.hidden = emoji.hidden = true;
  const field = form.querySelector("input");
  const plus = named(
    "إرفاق صورة",
    () => {
      emoji.hidden = true;
      picker.hidden = !picker.hidden;
    },
    "＋",
  );
  const smile = named(
    "رموز تعبيرية",
    () => {
      picker.hidden = true;
      emoji.hidden = !emoji.hidden;
    },
    "☺",
  );
  for (const k of p.media.all)
    picker.append(named(title(k), () => p.send(t, field.value.trim() || "صورة", k), tile(k)));
  for (const face of ["😂", "🤍", "😭", "👍", "😍", "🙏", "❤️", "🔥", "😅", "🥹", "👀", "☕"])
    emoji.append(
      button(
        "",
        () => {
          field.value += face;
          p.drafts.set(t, field.value);
        },
        face,
      ),
    );
  form.prepend(plus);
  form.querySelector("input").after(smile);
  form.before(picker, emoji);
}
