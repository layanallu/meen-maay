// Gesture recognizer shared by the physical edges, sheets, and notification cards.
// Leave vertical scrolling to the browser inside lists. Commit only after directional intent.
import { $, el, button, icon, px, py } from "./kit.js";

const reduced = matchMedia("(prefers-reduced-motion: reduce)");
export function motion(node, frames, duration = 330) {
  if (!reduced.matches) node.animate(frames, { duration, easing: "cubic-bezier(.19,.83,.22,1)" });
}

function drag(node, axis, move, finish, accepts = () => true) {
  let track;
  node.addEventListener("pointerdown", (e) => {
    if (!e.isPrimary || e.button || !accepts(e)) return;
    track = { x: px(e), y: py(e), id: e.pointerId, at: performance.now() };
    node.setPointerCapture(e.pointerId);
  });
  node.addEventListener("pointermove", (e) => {
    if (track?.id !== e.pointerId) return;
    const x = px(e) - track.x,
      y = py(e) - track.y;
    const d = axis === "x" ? x : y;
    if (!track.active) {
      if (Math.hypot(x, y) < 7) return;
      if (Math.abs(d) < Math.abs(axis === "x" ? y : x)) {
        track = null;
        return;
      }
      track.active = true;
    }
    track.d = d;
    move(d);
  });
  const end = (e) => {
    if (e.type === "lostpointercapture" && e.target !== node) return;
    if (track?.id !== e.pointerId) return;
    const state = track;
    track = null;
    if (!state.active) return;
    const cancel = e.type !== "pointerup";
    if (!cancel) {
      const suppress = (ev) => {
        ev.preventDefault();
        ev.stopImmediatePropagation();
      };
      node.addEventListener("click", suppress, { once: true, capture: true });
      setTimeout(() => node.removeEventListener("click", suppress, true), 180);
    }
    finish(cancel ? 0 : state.d, performance.now() - state.at);
  };
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) node.addEventListener(event, end);
}

export function dismissible(card, remove, banner = false) {
  drag(
    card,
    banner ? "y" : "x",
    (d) => {
      const delta = banner ? Math.min(0, d) : d;
      card.style.translate = banner ? "0 " + delta + "px" : delta + "px";
      card.style.opacity = Math.max(0.25, 1 - Math.abs(delta) / 270);
    },
    (d) => {
      const gone = banner ? d < -22 : Math.abs(d) > 75;
      const dest = banner ? "0 -160%" : Math.sign(d) * 120 + "%";
      motion(
        card,
        [
          { translate: card.style.translate, opacity: card.style.opacity },
          { translate: gone ? dest : "0 0", opacity: gone ? 0 : 1 },
        ],
        180,
      );
      card.style.translate = card.style.opacity = "";
      if (gone) setTimeout(remove, 160);
    },
  );
}

export function installSystem(phone) {
  const frame = $("phone"),
    app = $("app"),
    bar = $("home-bar"),
    lock = frame.querySelector(".lock");
  const shade = el("section", "system-sheet");
  shade.hidden = true;
  frame.append(shade);
  const available = () => phone.data && (phone.view || document.body.dataset.screen === "call");
  const close = () => {
    frame.classList.remove("sheet-open");
    shade.hidden = true;
    shade.replaceChildren();
    shade.style.translate = "";
  };
  phone.closeSheet = close;
  const show = (kind, pulling = false) => {
    if (!available()) return;
    close();
    shade.hidden = false;
    frame.classList.add("sheet-open");
    shade.dataset.kind = kind;
    const done = button("done", close, "تم");
    const heading = el(
      "div",
      "sheet-head",
      el("h2", "", { alerts: "الإشعارات", controls: "مركز التحكم", search: "بحث" }[kind]),
      done,
    );
    shade.append(heading);
    if (kind === "alerts") {
      const list = el("div", "alert-list");
      const refresh = () => {
        list.replaceChildren();
        if (!phone.notices.length) list.append(el("p", "empty", "ما فيه إشعارات"));
        for (const n of phone.notices) {
          const card = phone.noticeCard(n);
          dismissible(card, () => {
            phone.dismiss(n);
            refresh();
          });
          list.append(card);
        }
      };
      heading.firstChild.after(
        button(
          "clear",
          () => {
            phone.notices = [];
            refresh();
          },
          "مسح الكل",
        ),
      );
      shade.append(list);
      refresh();
    } else if (kind === "controls") {
      if (phone.handlers.roundPicker) shade.append(phone.handlers.roundPicker());
      const modes = phone.handlers.modes();
      const toggle = (label, symbol, value, action) => {
        const b = button(
          "control",
          () => {
            const on = b.getAttribute("aria-pressed") !== "true";
            if (action(on) !== false) b.setAttribute("aria-pressed", String(on));
          },
          icon(symbol),
          label,
        );
        b.setAttribute("aria-pressed", String(!!value));
        return b;
      };
      const slider = Object.assign(el("input"), { type: "range", min: 35, max: 100, value: phone.light || 100 });
      slider.oninput = () => {
        phone.light = slider.value;
        frame.style.setProperty("--dimming", 1 - slider.value / 100);
      };
      shade.append(
        el(
          "div",
          "switches",
          toggle("نمط الطيران", "air", modes.airplane, (on) => {
            if (on && phone.handlers.inCall()) {
              phone.handlers.toast("أنت في مكالمة الحين");
              return false;
            }
            phone.handlers.setMode("airplane", on);
          }),
          toggle("صامت", "mute", phone.silent, (on) => {
            phone.silent = on;
          }),
          toggle("توفير الطاقة", "battery", modes.lowPower, (on) => phone.handlers.setMode("lowPower", on)),
          toggle("الكشاف", "torch", $("torch").getAttribute("aria-pressed") === "true", () => $("torch").click()),
        ),
        el("label", "brightness", "سطوع الشاشة", slider),
      );
      if (document.body.dataset.screen === "lock")
        shade.append(button("control shortcut", () => phone.relock(), icon("phone"), "قفل الشاشة"));
    } else {
      const field = Object.assign(el("input", "find"), { type: "search", placeholder: "بحث في التطبيقات" });
      const results = el("div", "results");
      const filter = () => {
        const q = field.value.trim().toLowerCase();
        results.replaceChildren(
          ...phone.appNames
            .filter(([id, title]) => (title + id).toLowerCase().includes(q))
            .map(([id]) => phone.appButton(id)),
        );
        if (!results.children.length) results.append(el("p", "empty", "ما فيه نتائج"));
      };
      field.oninput = filter;
      field.onkeydown = (e) => {
        if (e.key === "Enter") results.querySelector("button")?.click();
      };
      shade.append(field, results);
      filter();
      if (!pulling) field.focus();
    }
    shade.append(el("div", "grip"));
    if (!pulling)
      motion(shade, [
        { transform: "translateY(-35%)", opacity: 0 },
        { transform: "none", opacity: 1 },
      ]);
  };
  phone.search = () => show("search");
  phone.relock = () => {
    if (document.body.dataset.screen !== "lock") return;
    phone.keepRecent();
    phone.close();
    $("notices").replaceChildren(
      ...phone.notices.map((n) => {
        const card = phone.noticeCard(n);
        dismissible(card, () => {
          phone.dismiss(n);
          card.remove();
        });
        return card;
      }),
    );
    motion(lock, [
      { translate: "0 -45%", opacity: 0 },
      { translate: "0 0", opacity: 1 },
    ]);
  };
  phone.center = () => show("alerts");
  phone.refreshSheet = () => {
    if (!shade.hidden && shade.dataset.kind === "alerts") show("alerts", true);
  };
  drag(
    shade,
    "y",
    (d) => (shade.style.translate = "0 " + Math.min(0, d) + "px"),
    (d) => {
      if (d < -54) close();
      else {
        motion(shade, [{ translate: shade.style.translate }, { translate: "0 0" }]);
        shade.style.translate = "";
      }
    },
    (e) => !e.target.closest("button,input,.results,.alert-list"),
  );
  for (const [side, kind, title] of [
    ["left", "controls", "مركز التحكم"],
    ["right", "alerts", "الإشعارات"],
  ]) {
    const edge = button("edge " + side, () => show(kind));
    edge.setAttribute("aria-label", title);
    frame.append(edge);
    drag(
      edge,
      "y",
      (d) => {
        if (shade.hidden) show(kind, true);
        shade.style.translate = "0 " + Math.min(0, d - shade.clientHeight) + "px";
      },
      (d) => {
        if (d < 40) return close();
        motion(shade, [{ translate: shade.style.translate }, { translate: "0 0" }]);
        shade.style.translate = "";
      },
      available,
    );
  }
  const unlock = () => {
    if (!phone.data || phone.view || document.body.dataset.screen !== "lock") return;
    phone.home();
    motion(
      $("home"),
      [
        { scale: 1.19, opacity: 0 },
        { scale: 1, opacity: 1 },
      ],
      420,
    );
  };
  drag(
    lock,
    "y",
    (d) => {
      lock.style.translate = "0 " + Math.min(d, 0) + "px";
      lock.style.opacity = Math.max(0.15, 1 + Math.min(0, d) / 340);
    },
    (d, ms) => {
      if (d < -55 || (d < -22 && ms < 220)) unlock();
      else
        motion(lock, [
          { translate: lock.style.translate, opacity: lock.style.opacity },
          { translate: "0 0", opacity: 1 },
        ]);
      lock.style.opacity = lock.style.translate = "";
    },
    (e) => !e.target.closest("button:not(#unlock),.notices"),
  );
  lock.onclick = (e) => {
    if (e.target === lock && e.clientY > lock.getBoundingClientRect().bottom - 80) unlock();
  };
  $("unlock").onclick = unlock;
  bar.onclick = () => (!shade.hidden ? close() : phone.view === "home" ? phone.recents() : phone.home());
  let lifted;
  drag(
    bar,
    "y",
    (d) => {
      lifted = shade.hidden ? (phone.view && !app.hidden ? app : null) : shade;
      if (lifted) {
        lifted.style.translate = "0 " + Math.min(0, d * 0.6) + "px";
        lifted.style.scale = Math.max(0.68, 1 + Math.min(0, d) / 900);
        lifted.style.borderRadius = "40px";
      }
    },
    (d, ms) => {
      const start = lifted ? { translate: lifted.style.translate, scale: lifted.style.scale } : {};
      if (lifted) lifted.style.translate = lifted.style.scale = lifted.style.borderRadius = "";
      if (d > -32) {
        if (lifted) motion(lifted, [start, { scale: 1, translate: "0 0" }]);
        return;
      }
      if (!shade.hidden) return close();
      if (ms > 550 || phone.view === "home") phone.recents();
      else phone.home();
    },
  );
  const back = el("div", "back-edge");
  frame.append(back);
  drag(
    back,
    "x",
    (d) => (app.style.translate = Math.min(0, d) + "px"),
    (d) => {
      const at = app.style.translate;
      app.style.translate = "";
      if (d < -65) $("app-back").click();
      else motion(app, [{ translate: at }, { translate: "0 0" }]);
    },
  );
  dismissible(
    $("banner"),
    () => {
      $("banner").hidden = true;
    },
    true,
  );
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!shade.hidden) close();
    else if (phone.view && !app.hidden) $("app-back").click();
    else if (phone.view === "recents") phone.home();
  });
}
