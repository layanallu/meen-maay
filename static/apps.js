// What each everyday app does. Mixed into Phone, where "name" is the item opened inside the app.
import { dayName, daysAhead, minutesLeft, stamp } from "./dates.js";
import { icon, el, button, initial, $ } from "./kit.js";
import { gallery } from "./memories.js";
import { agentsApp } from "./agents.js";

const rtl = (text) => Object.assign(el("b", "", text), { dir: "rtl", style: "direction: rtl" });

const switchRow = (text, on, change, detail = "") => {
  const row = button(
    "line switch-row",
    () => {
      const next = row.getAttribute("aria-checked") !== "true";
      row.setAttribute("aria-checked", String(next));
      change(next);
    },
    el("span", "", text, ...(detail ? [el("small", "", detail)] : [])),
    el("i", "switch"),
  );
  row.setAttribute("role", "switch");
  row.setAttribute("aria-checked", String(on));
  return row;
};

export const apps = {
  photos: gallery,

  mail(subject) {
    const { mail } = this.data;
    if (subject) {
      const item = mail.find((m) => m.text === subject);
      return [
        el(
          "div",
          "row flat",
          el("span", "avatar", initial(item.from)),
          el("span", "row-text", el("b", "", item.from), el("time", "", stamp(item.when, true))),
        ),
        el("p", "letter", item.body),
      ];
    }
    return mail.map((item) => {
      const row = button(
        `row${item.read ? "" : " unread"}`,
        () => {
          item.read = true;
          this.open("mail", item.text);
        },
        el("span", "avatar", initial(item.from)),
        el(
          "span",
          "row-text",
          el("span", "from", el("b", "", item.from), el("time", "", item.at)),
          el("span", "one-line", item.text),
        ),
      );
      return row;
    });
  },

  dialer(person) {
    if (person) {
      const calls = this.data.recents.filter((r) => r.from === person);
      return [
        el("div", "joke small", el("span", "avatar big", initial(person)), el("h3", "", person)),
        button(
          "wide solid",
          () => this.handlers.toast(this.handlers.inCall() ? "أنت في مكالمة الحين" : "الخط مشغول. جرب بعد شوي"),
          "اتصال",
        ),
        ...calls.map(({ when, missed }) =>
          el(
            "div",
            `line${missed ? " missed" : ""}`,
            el("b", "", missed ? "فائتة" : "واردة"),
            el("span", "", stamp(when, true)),
          ),
        ),
      ];
    }
    return this.data.recents.map(({ from, at, missed }) =>
      button(
        `row${missed ? " missed" : ""}`,
        () => this.open("dialer", from),
        el("span", "avatar", initial(from)),
        el(
          "span",
          "row-text",
          el("span", "from", el("b", "", from), el("time", "", at)),
          el("span", "one-line", missed ? "مكالمة فائتة" : "مكالمة واردة"),
        ),
      ),
    );
  },

  cards() {
    const { card, masked } = this.data.bank;
    const shown = this.ui.cardShown;
    return [
      el(
        "div",
        "id-card",
        el("div", "id-head", el("b", "", "بنك الديرة"), el("span", "", "بطاقة صراف")),
        el("h3", "ltr", shown ? card : masked),
        el("p", "", this.data.identity.name),
      ),
      ...(shown ? [this.copyRow("رقم البطاقة", card)] : []),
      button(
        "text-action",
        () => {
          this.ui.cardShown = !shown;
          this.open("bank", this.thread);
        },
        shown ? "إخفاء رقم البطاقة" : "إظهار رقم البطاقة",
      ),
      this.copyRow("الآيبان", this.data.bank.iban),
      el("p", "note", "أرقام تدريبية خاصة بالجولة"),
      ...(this.data.bank.expiry
        ? [
            el("p", "note", "انتهاء البطاقة " + this.data.bank.expiry),
            button(
              "action",
              () => {
                this.ui.renewed = true;
                this.open("bank", this.thread);
              },
              this.ui.renewed ? "تم تسجيل طلب التجديد" : "تجديد البطاقة مجانًا",
            ),
          ]
        : []),
      switchRow(
        "إيقاف مؤقت",
        this.frozen,
        (on) => {
          this.frozen = on;
          this.handlers.toast(on ? "البطاقة موقوفة. ما احتجت رمز ولا مكالمة" : "البطاقة شغالة");
        },
        "تسويه بنفسك، بدون ما تكلم أحد",
      ),
    ];
  },

  voiceNote(text) {
    const bars = el(
      "span",
      "wave",
      ...Array.from({ length: 22 }, (_, i) => {
        const bar = el("i");
        bar.style.height = `${5 + Math.abs(Math.sin(i * 1.7)) * 15}px`;
        return bar;
      }),
    );
    const note = button(
      "bubble voice-note",
      () => {
        if (this.handlers.inCall()) return this.handlers.toast("أنت في مكالمة. الفويس يصبر");
        note.classList.toggle("playing");
      },
      el("b", "", text.split(" ").pop()),
      bars,
    );
    note.setAttribute("aria-label", text);
    return note;
  },

  files(name) {
    if (!name) {
      return this.data.files.map((file) =>
        button(
          "row",
          () => this.open("files", file.name),
          icon(file.meta.startsWith("مجلد") ? "files" : "doc"),
          el("span", "row-text", el("b", "", file.name), el("span", "one-line", file.meta)),
        ),
      );
    }
    const file = this.data.files.find((f) => f.name === name);
    if (file.open) return this.idFile();
    if (file.meta.startsWith("مجلد")) return [el("p", "empty", "فاضي. بكرة نكمله.")];
    const version = this.data.files.indexOf(file);
    return [
      el(
        "div",
        "paper",
        el("h3", "", this.data.identity.name),
        el("p", "", "السيرة الذاتية"),
        el("h4", "", "المهارات"),
        el("p", "", "العمل تحت الضغط، والعمل بدون ضغط"),
        el("h4", "", "الخبرات"),
        el(
          "p",
          "",
          version === 1
            ? "مذكورة في النسخة الثانية"
            : version === 2
              ? "مذكورة في النسخة الأخيرة"
              : "خبرة في تعديل السيرة الذاتية",
        ),
        el("h4", "", "الهوايات"),
        el("p", "", "القراءة (عناوين)"),
      ),
    ];
  },

  settings() {
    const { airplane, lowPower, freeVoice, canUseFreeVoice, testing, browserEars, canUseBrowserEars } =
      this.handlers.modes();
    const plane = switchRow(
      "نمط الطيران",
      airplane,
      (on) => {
        if (on && this.handlers.inCall()) {
          plane.setAttribute("aria-checked", "false");
          return this.handlers.toast("أنت في مكالمة. اقفلها أول");
        }
        this.handlers.setMode("airplane", on);
      },
      "تمشى بالجوال، ومحد يدق عليك",
    );
    const free = switchRow(
      "صوت المتصفح",
      freeVoice,
      (on) => {
        if (on && !canUseFreeVoice) {
          free.setAttribute("aria-checked", "false");
          return this.handlers.toast("متصفحك ما فيه صوت عربي. افتحها من Edge");
        }
        this.handlers.setMode("freeVoice", on);
      },
      "صوت Edge المجاني، وما يصرف من حد صوت Groq",
    );
    return [
      el(
        "div",
        "post",
        plane,
        ...(testing ? [free] : []),
        ...(canUseBrowserEars
          ? [
              switchRow(
                "سمع المتصفح",
                browserEars,
                (on) => this.handlers.setMode("browserEars", on),
                "يفهم كلامك من Edge بدل Groq. جرب أيهم أدق معك، يشتغل من المكالمة الجاية",
              ),
            ]
          : []),
        switchRow(
          "نمط الطاقة المنخفضة",
          lowPower,
          (on) => this.handlers.setMode("lowPower", on),
          "قراءة وكتابة بدون صوت، وما يصرف من حد الصوت",
        ),
      ),
      el(
        "div",
        "post",
        switchRow(
          "صامت",
          this.silent,
          (on) => {
            this.silent = on;
          },
          "يوقف صوت الإشعارات",
        ),
        el(
          "div",
          "line",
          el("span", "", "التوكنز"),
          button("link", () => this.open("tokens"), "افتح"),
        ),
        el(
          "div",
          "line",
          el("span", "", "الكواليس"),
          button("link", () => this.open("agents"), "افتح"),
        ),
      ),
      el(
        "div",
        "post",
        ...this.data.settings.map(({ text, value }) =>
          el("div", "line", el("span", "", text), el("b", "soft", value)),
        ),
      ),
    ];
  },

  // What the server would say if it could: the queue, the minutes, and what to do meanwhile.
  tips() {
    const tip = this.tip;
    const box = el("div", "tips");
    const fact = (label, value) => el("div", "line", el("span", "", label), rtl(value));
    if (tip?.kind === "queue") {
      const ahead = tip.place - 1;
      box.append(
        el(
          "div",
          "tip-card",
          el("small", "", "مكانك في الطابور"),
          el("strong", "", String(tip.place)),
          el("p", "", ahead === 1 ? "قدامك واحد" : ahead ? `قدامك ${ahead === 2 ? "اثنين" : ahead}` : "أنت اللي بعدهم"),
        ),
        fact("الباقي تقريبًا", minutesLeft(tip.wait)),
        el("p", "note", "الوقت تقدير من طول المكالمات العادية. ممكن يجي دورك أسرع أو يتأخر شوي."),
        el("h4", "", "وش تسوي لين يجي دورك؟"),
        el("p", "", "تفرج على الجوال وافتح اللي تبي من التطبيقات، بس خلك بالصفحة. جوالك بيدق هنا أول ما يفضى خط."),
      );
    } else if (tip?.kind === "over") {
      box.append(
        el("div", "tip-card", el("strong", "", tip.title), el("p", "", tip.why)),
        ...(tip.back ? [fact("المكالمات ترجع", tip.back)] : []),
        el("p", "", "تقدر تتفرج على الجوال وتفتح تطبيقاته عادي، بس ما راح تجيك مكالمات."),
      );
    } else if (tip?.kind === "low") {
      box.append(el("div", "tip-card", el("strong", "", "دقايقك قربت تخلص"), el("p", "", tip.text)));
    } else {
      box.append(
        el("div", "tip-card", el("strong", "", "ما فيه انتظار"), el("p", "", "إذا انشغلت الخطوط، بيجيك هنا كم قدامك وكم باقي.")),
      );
    }
    box.append(
      el("h4", "", "تلميحات وأنت على الخط"),
      el("p", "", "قاطعه واسأله، فهو يسمعك طول الوقت. والتطبيقات تفتحها وأنت تكلمه، وفيها اللي يأكد كلامه أو يكذبه."),
    );
    if (!this.handlers.preview)
      this.handlers.usage().then((data) => {
        if (!data?.live || !box.isConnected) return;
        const left = Math.max(0, data.live.of - data.live.used);
        box.append(fact("دقايقك الباقية اليوم", `${Math.floor(left * 10) / 10} من ${data.live.of}`));
      });
    return [box];
  },

  // This player's own consumption only: no keys, names or call content.
  tokens() {
    const box = el("div", "tokens", el("p", "note", "لحظة..."));
    const people = {
      caller: "المتصل",
      watcher: "المراقب",
      planner: "المخطط",
      operator: "المنفذ",
      reviewer: "المراجع",
      player: "لاعب محاكى",
      evaluator: "المقيّم",
    };
    const n = (value) => value.toLocaleString("en-US");
    const short = (value) => String(Math.round(value * 10) / 10);
    let ratio = false;
    const paint = (data) => {
      const { live, voice } = data;
      const most = data.agents[0]?.[1] || 1;
      const left = live ? Math.max(0, live.of - live.used) : 0;
      const ring = live
        ? el("div", "ring", el("b", "", short(left)), el("small", "", `دقيقة باقية من ${n(live.of)}`))
        : el("div", "ring", el("b", "", n(voice.tts)), el("small", "", "جملة منطوقة"));
      ring.style.setProperty("--full", String(live ? left / live.of : 1));
      ring.classList.toggle("low", Boolean(live) && left / live.of < 0.2);
      const peak = Math.max(...data.calls, 1);
      box.replaceChildren(
        ...(this.handlers.preview ? [el("p", "demo-tag", "بيانات توضيحية · المعاينة فقط")] : []),
        el(
          "div",
          "token-top",
          ring,
          el(
            "div",
            "",
            el("p", "", "توكنزك اليوم"),
            el("h3", "", n(data.tokens)),
            el("p", "note", `${n(data.requests)} طلب للنماذج`),
          ),
        ),
        el(
          "p",
          "note",
          live
            ? "هذا استهلاكك أنت بس. صوت المتصل ينحسب بالدقيقة، واللي وراه يفكرون بالتوكنز."
            : "هذا استهلاكك أنت بس، من هذا المتصفح.",
        ),
        el(
          "div",
          "inline",
          el("h4", "", "مين صرفها؟"),
          button(
            "text-action",
            () => {
              ratio = !ratio;
              paint(data);
            },
            ratio ? "عرض الأعداد" : "عرض النسب",
          ),
        ),
        ...(data.agents.length
          ? data.agents.map(([who, count]) => {
              const bar = el("i");
              bar.style.width = `${Math.max(2, (count / (ratio ? data.tokens || 1 : most)) * 100)}%`;
              return el(
                "div",
                "spender",
                el("span", "", people[who] || who),
                el("b", "", ratio ? ((count * 100) / (data.tokens || 1)).toFixed(1) + "%" : n(count)),
                el("div", "usage", bar),
              );
            })
          : [el("p", "note", data.demo ? "الوضع التجريبي ما يصرف توكنز." : "ما صرفت شي اليوم.")]),
        ...(data.calls.length
          ? [
              el("h4", "", "آخر مكالماتك"),
              el(
                "div",
                "spark",
                ...data.calls.map((count) => {
                  const bar = el("i");
                  bar.style.height = `${(count / peak) * 100}%`;
                  bar.title = n(count);
                  bar.tabIndex = 0;
                  bar.setAttribute("role", "button");
                  bar.setAttribute("aria-label", n(count) + " توكن");
                  bar.onclick = () => this.handlers.toast(n(count) + " توكن لهذه المكالمة");
                  bar.onkeydown = (e) => {
                    if (e.key === "Enter") bar.click();
                  };
                  return bar;
                }),
              ),
            ]
          : []),
        ...(data.models.length || live ? [el("h4", "", "النماذج")] : []),
        ...(live ? [el("div", "line", el("span", "", "صوت المتصل", el("small", "", "مكالمة حية")), rtl(`${short(live.used)} دقيقة`))] : []),
        ...data.models.map(([model, times, count]) =>
          el("div", "line", el("span", "", model, el("small", "", `${n(times)} طلب`)), el("b", "", n(count))),
        ),
      );
    };
    if (this.handlers.preview) {
      paint({
        live: { used: 3.5, of: 10 },
        voice: { tts: 0, stt: 0 },
        agents: [
          ["watcher", 2510],
          ["planner", 1100],
          ["operator", 560],
          ["reviewer", 210],
        ],
        tokens: 4380,
        requests: 18,
        calls: [590, 860, 1180, 1750],
        models: [["نموذج تجريبي", 18, 4380]],
      });

      return [box];
    }
    const refresh = async () => {
      const data = await this.handlers.usage();
      if (data) paint(data);
      else if (!box.querySelector(".ring")) box.replaceChildren(el("p", "empty", "ما وصلنا للسيرفر. نحاول مرة ثانية."));
      setTimeout(() => {
        if (box.isConnected && this.view === "tokens") refresh();
      }, 4000);
    };
    refresh();
    return [box];
  },

  agents() {
    return agentsApp({
      preview: this.handlers.preview,
      getCall: this.handlers.getCall,
      onStage: this.handlers.onStage,
    });
  },
};
