import { dismissible } from "./system.js";
import { fitPhone } from "./kit.js";
import { agentsApp } from "./agents.js";
import { hour, longHour, minutesLeft } from "./dates.js";
import { LiveLine } from "./live-line.js";
import { Phone, noticeIcon } from "./phone.js";
import { services } from "./services.js";
import {
  DEAD_LEVEL, Fault, Listener, Ringtone, askForMic, canListen, chooseMic, restCloudVoice, hasArabicVoice, setCaptionsOnly, setFreeVoice, setBrowserEars, hasBrowserEars, usesCloudVoice, currentMic, listMics, openMic, watchMic, hasVoice, setCloud, setSpeaker, speak, stopSpeaking, unlock, voiceName, voicesReady,
} from "./speech.js";

const $ = (id) => document.getElementById(id);
const all = (selector) => document.querySelectorAll(selector);
const sound = new Ringtone();
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const phoneSized = matchMedia("(max-width: 759px)");

const memory = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch { /* private mode */ } },
};

const player = memory.get("player")
  || Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
memory.set("player", player);

// Open /?dev=1 once to show logs and agents, /?dev=0 to hide them.
const devFlag = new URLSearchParams(location.search).get("dev");
if (devFlag !== null) memory.set("dev", devFlag);
const dev = memory.get("dev") === "1";
// The log button also shows on the machine that runs the server.
const canShareLog = dev || (["localhost", "127.0.0.1"].includes(location.hostname) && memory.get("dev") !== "0");

let booted;
let health = {}; // What the server offers. Filled before "booted" is done, since a quick player is already waiting for it
let micAllowed = true;
// Low power mode: silent means the caller is read, typing means the player writes.
const power = { silent: false, typing: false, manual: memory.get("lowPower") === "1", until: 0 };
let airplane = false;
let browserEars = memory.get("browserEars") === "1";
setBrowserEars(browserEars);
let toldNoVoice = false;
let freeVoice = memory.get("freeVoice") === "1";
setFreeVoice(freeVoice);
let name = "";
let call = null;
const host = memory.get("host") === "1"; // Set by opening the host's page, so own tests stay out of the numbers
api("/visit", { player, host }).catch(() => {});

// --- Helpers ------------------------------------------------------------------

async function api(path, body) {
  const signal = AbortSignal.timeout(45000);
  const response = await fetch(`/api${path}`, body === undefined ? { signal } : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  }).catch((error) => { throw new Fault(error.name === "TimeoutError" ? "brain:slow" : "line:offline"); });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw Object.assign(new Error(typeof data.detail === "string" ? data.detail : ""), {
      status: response.status, after: Number(response.headers.get("retry-after")) || 0,
    });
  }
  return data;
}

function show(screen) {
  all(".screen").forEach((s) => { s.hidden = s.dataset.name !== screen; });
  document.body.dataset.screen = screen;
}

function toggle(button, on) {
  button.setAttribute("aria-pressed", String(on));
}

function paintClock() {
  const now = new Date();
  const time = hour(now);
  $("clock").textContent = time;
  $("sb-time").textContent = time;
  const day = now.toLocaleDateString("ar-SA-u-ca-gregory-nu-latn", { weekday: "long", day: "numeric", month: "long" });
  const hijri = now.toLocaleDateString("ar-SA-u-ca-islamic-umalqura-nu-latn", { day: "numeric", month: "long" });
  $("date").textContent = `${day} · ${hijri}`;
}

function fitFrame() {
  const filled = document.fullscreenElement || matchMedia("(display-mode: fullscreen)").matches;
  $("phone").classList.toggle("framed", !phoneSized.matches || Boolean(filled));
  fitPhone();
}

function goFullscreen() {
  if (phoneSized.matches && !document.fullscreenElement) {
    document.documentElement.requestFullscreen?.({ navigationUI: "hide" }).catch(() => {});
  }
}

function browserName() {
  const agent = navigator.userAgent;
  const browser = /Edg\//.test(agent) ? "Edge" : /CriOS|Chrome\//.test(agent) ? "Chrome" : /Safari\//.test(agent) ? "Safari" : "Other";
  const system = /iPhone|iPad/.test(agent) ? "iOS" : /Android/.test(agent) ? "Android" : /Mac/.test(agent) ? "macOS" : /Windows/.test(agent) ? "Windows" : "Other";
  return `${browser} ${system}`;
}

// --- Lock screen and ringing ----------------------------------------------------

function lockCard(notice, time) {
  const card = phone.noticeCard(notice);
  dismissible(card,()=>{phone.dismiss(notice);card.remove();});
  $("notices").prepend(card);
  return card;
}

function addNotice(notice) {
  const added = phone.add(notice);
  if (phone.view) banner(added, 5000);
  else {
    lockCard(added, "الآن");
    if (!phone.silent) sound.chime();
    navigator.vibrate?.(60);
  }
}

function setBattery(percent) {
  $("battery").setAttribute("width", String(18.6 * percent / 100));
  phone.data.settings.unshift({ text: "البطارية", value: `${percent}%` });
}

function timeAgo(minutes) {
  return longHour(new Date(Date.now() - minutes * 60000));
}

async function waitForCall() {
  recharge();
  clearInterval(over);
  phone.data=null;
  paintClock();
  $("notices").replaceChildren();
  phone.close();
  $("call-back").hidden = true;
  show("lock");
  await booted;
  const live = Boolean(health.live) && !power.silent;
  if (!live && !hasVoice() && !power.silent) {
    await voicesReady(8000);
    // Asked once per visit. After that the calls are read, and the voice returns by itself when it loads.
    if (!hasVoice() && !toldNoVoice) {
      toldNoVoice = true;
      if (!await rescue(health.browserVoice ? "voice:none" : "voice:down")) return;
    }
  }
  try {
    const [data] = await Promise.all([
      api("/calls", {
        player, name, provider: $("provider").value || null, voiced: !live && usesCloudVoice() && !airplane, live, host,
        device: { browser: browserName(), mic: canListen() && micAllowed, voice: voiceName() },
      }),
      wait(1100),
    ]);
    call = {
      ...data, live, active: false, busy: false, muted: false, typing: power.typing || !(live || canListen()) || !micAllowed,
      spoken: -1, deaf: 0, silences: 0, failures: 0, received: 0, offered: new Map(), turns: 0, waited: null, digits: "",
    };
    phone.load(data.phone);
    setBattery(38 + Math.floor(Math.random() * 48));
    for (const notice of data.phone.lockscreen) {
      phone.restore(notice, timeAgo(notice.ago));
      lockCard(notice, timeAgo(notice.ago)).classList.add("still");
    }
    await wait(1400);
    await untilReachable(data.id);
    if (call.id !== data.id) return;
    if (data.short) tell({ kind: "low", text: `باقي ${minutesLeft(Math.round(data.short / 60))} تقريبًا من مكالمات اليوم، فالمكالمة الجاية بتكون قصيرة.` });
    for (const notice of data.notices) {
      addNotice(notice);
      await wait(1300 + Math.random() * 1500);
    }
    await wait(1800 + Math.random() * 2600);
    // The phone rings over whatever the player opened.
    if (phone.view) await wait(3500);
    await untilReachable(data.id);
    if (call.id !== data.id) return;
    await ring(call);
  } catch (error) {
    if (error.status === 422) {
      show("ask");
      $("name-error").textContent = error.message;
      return;
    }
    if (OVER.test(error.message)) return restForToday(error.message, error.after);
    // A browser voice can take this call while the cloud voice rests.
    if (/^voice:/.test(error.message) && restCloudVoice(error.after)) return waitForCall();
    if (await rescue(reasonOf(error), "", error.after)) waitForCall();
  }
}

// --- Ringing ------------------------------------------------------------------------

let tipCard = null;

// The tips app's notification: one card on the lock screen, or a banner while an app is open. Changed words are quiet.
function tell(state, loud = true) {
  tipCard?.remove();
  tipCard = null;
  const notice = phone.tell(state);
  if (!notice) return;
  if (phone.view) {
    if (loud && phone.view !== "tips") banner(notice, 6000);
  } else tipCard = lockCard(notice, "الآن");
  if (!loud) return tipCard?.classList.add("still");
  if (!phone.silent) sound.chime();
  navigator.vibrate?.(60);
}

const OVER = /^(live:(day|player|network|total|credit|key|model)|brain:(full|credit|daily))$/; // Before a call, never during one
let over = 0;

// No minutes are left. The phone stays open to look around in, and no call comes until they are back.
async function restForToday(reason, after) {
  const why = WHY[reason] || ANY[reason.split(":")[0]];
  sound.stop();
  call = null;
  if (!phone.data) phone.load(await api("/phone", { name }));
  if (document.body.dataset.screen !== "lock") {
    phone.close();
    show("lock");
  }
  $("call-back").hidden = true;
  const sure = /^live:(day|player|network)$|^brain:full$/.test(reason); // Nobody knows when an empty balance is filled
  const back = new Date(Date.now() + after * 1000);
  const day = back.toDateString() === new Date().toDateString() ? "اليوم" : "بكرة"; // The server's midnight may not be the player's
  tell({
    kind: "over", why, title: sure ? "خلصت مكالمات اليوم" : reason === "live:total" ? "خلصت كل المكالمات" : "المكالمات واقفة الحين",
    back: sure ? `${day} ${longHour(back)}` : "",
    text: `${why} تقدر تتفرج على الجوال، بس ما راح تجيك مكالمات${sure ? ` لين ${day} ${longHour(back)}` : ""}.`,
  });
  clearInterval(over);
  // The host may add minutes at any time, so this asks instead of waiting for midnight
  over = setInterval(async () => {
    if (call || phone.tip?.kind !== "over") return clearInterval(over);
    const { open } = await api(`/open?player=${player}`).catch(() => ({}));
    if (!open || call) return;
    clearInterval(over);
    waitForCall();
  }, 60000);
}

const RINGS = 30; // Seconds before an unanswered live call is missed, and its line goes to the next player

async function ring(current) {
  if (current.live && !await freeLine(current)) return;
  phone.close();
  $("banner").hidden = true;
  $("call-back").hidden = true;
  show("ringing");
  keepAwake();
  sound.start();
  if (!current.live) return;
  current.ringing = Date.now();
  clearInterval(current.ringer);
  // Checked often instead of once, because a phone stops all timers while the player is in another app
  current.ringer = setInterval(() => {
    if (Date.now() - current.ringing > RINGS * 1000) miss(current);
  }, 500);
}

// Live calls share a few lines. The phone rings when one is free, and waiting costs nothing.
async function freeLine(current) {
  while (current === call) {
    const { place, wait: minutes } = await api(`/calls/${current.id}/line`, {});
    if (current !== call) return false;
    if (!place) {
      if (phone.tip?.kind === "queue") tell(null);
      return true;
    }
    if (place !== phone.tip?.place || minutes !== phone.tip?.wait) {
      const ahead = place === 1 ? "أنت اللي بعدهم" : `قدامك ${place === 2 ? "واحد" : place === 3 ? "اثنين" : place - 1}`;
      // Loud when he enters the queue and when he is next. Other changes are only on the screen
      tell({ kind: "queue", place, wait: minutes, text: `الخطوط مشغولة، و${ahead}. باقي ${minutesLeft(minutes)} تقريبًا، وجوالك بيدق هنا.` },
        phone.tip?.kind !== "queue" || place === 1 && phone.tip.place !== 1);
    }
    keepAwake();
    await wait(3000);
  }
  return false;
}

function miss(current) {
  clearInterval(current.ringer);
  if (current !== call || current.active || document.body.dataset.screen !== "ringing") return;
  sound.stop();
  api(`/calls/${current.id}/missed`, {}).catch(() => {});
  const now = new Date();
  phone.data.recents.unshift({ from: "غير معروف", missed: true, when: now, at: hour(now) });
  lockCard({ app: "الهاتف", icon: "phone", text: "مكالمة فايتة من رقم غير معروف", open: "dialer", at: "الآن" });
  show("lock");
  $("call-back").hidden = false;
}

async function callBack() {
  const current = call;
  $("call-back").hidden = true;
  unlock();
  try {
    await ring(current);
  } catch (error) {
    if (OVER.test(error.message)) return restForToday(error.message, error.after);
    if (await rescue(reasonOf(error), "", error.after)) waitForCall();
  }
}

let awake = null;
async function keepAwake() {
  if (awake && !awake.released) return;
  awake = await navigator.wakeLock?.request("screen").catch(() => null);
}

// --- Low power and airplane mode ----------------------------------------------------

// No call comes in while airplane mode is on, or while the player is in Settings.
async function untilReachable(id) {
  while (call?.id === id && (airplane || phone.view === "settings")) await wait(400);
}

function setAirplane(on) {
  airplane = on;
  document.body.classList.toggle("airplane", on);
}

function paintPower() {
  setCaptionsOnly(power.silent);
  document.body.classList.toggle("low-power", power.silent || power.typing);
}

// From Settings: reading and typing, with the agents still thinking. It costs no voice quota.
function setLowPower(on) {
  power.manual = on;
  memory.set("lowPower", on ? "1" : "0");
  Object.assign(power, { silent: on, typing: on, until: 0 });
  paintPower();
  if (!call?.active) {
    if (call) call.typing = on || !canListen() || !micAllowed;
    return;
  }
  stopSpeaking();
  call.listener.stop();
  listening(false);
  setTyping(on || !canListen());
  if (!on) $("captions").hidden = heard() && !call.typing;
  listen(call);
}

// After a failure, normal mode is tried again on a later call without asking.
function recharge() {
  if (!power.manual && power.until && Date.now() > power.until) {
    Object.assign(power, { silent: false, typing: false, until: 0 });
  }
  if (power.manual) Object.assign(power, { silent: true, typing: true });
  paintPower();
}

const HOW = {
  voice: "بتقرأ كلامه مكتوب، وهو يسمعك عادي",
  ears: "بتسمعه عادي، وترد عليه كتابة",
  both: "بتقرأ كلامه، وترد عليه كتابة",
  live: "بتقرأ كلام المتصل، وترد عليه كتابة",
};

// The browser only knows about the network adapter, so the server checks for real internet.
const online = () => api("/online").then((data) => data.online, () => true);

// "Could not connect" means one blocked service, or no internet at all.
async function trueReason(reason) {
  if (!/^(voice|ears):offline$/.test(reason)) return reason;
  return await online() ? reason.replace("offline", "down") : "brain:offline";
}

// Low power replaces the voice or the hearing. Without a model or internet there is no caller to talk to.
function savings(reason) {
  const service = reason.split(":")[0];
  if (service === "live") return "live"; // Written calls do not use live minutes
  return { voice: !power.silent, ears: !power.typing }[service] ? service : null;
}

// Offers to go on without the part that failed. Resolves to true when the player accepts.
let asking = null;
async function rescue(error, tech = "", seconds = 0) {
  if (asking) return asking;
  asking = (async () => {
    const reason = await trueReason(error);
    const saving = savings(reason);
    if (saving) return ask(reason, saving, tech, seconds);
    await powerOff(reason, tech, seconds);
    return false;
  })();
  try {
    return await asking;
  } finally {
    asking = null;
  }
}

async function ask(reason, saving, tech, after) {
  const current = call;
  const during = Boolean(current?.active);
  if (during) {
    current.listener.stop();
    listening(false);
    weakLine(current, true);
    $("phone").classList.add("draining");
    await wait(900);
    if (!current.active) {
      $("phone").classList.remove("draining");
      return false;
    }
  }
  if (during) current.waited = undefined; // Reading this sheet is not a slow reply
  phone.close();
  $("banner").hidden = true;
  $("power-why").textContent = whyText(reason, after);
  $("power-how").textContent = (saving === "ears" && power.silent) || (saving === "voice" && power.typing) ? HOW.both : HOW[saving];
  $("power").hidden = false;
  sound.chime();
  navigator.vibrate?.(120);
  $("power-yes").focus();
  const accepted = await new Promise((resolve) => {
    $("power-yes").onclick = () => resolve(true);
    $("power-no").onclick = () => resolve(false);
    if (during) current.release = () => resolve(false); // The player hung up instead
  });
  $("power").hidden = true;
  $("phone").classList.remove("draining");
  if (during) {
    current.release = null;
    weakLine(current, false);
    if (!current.active) return false;
  }
  if (!accepted) {
    await powerOff(reason, tech, after, true);
    return false;
  }
  await saveEnergy(reason, saving, after);
  return true;
}

async function saveEnergy(reason, saving, after) {
  power.until = Date.now() + (reason === "live:total" ? 86400 : Math.max(120, after)) * 1000;
  if (saving === "live") power.silent = power.typing = true;
  if (saving === "voice") power.silent = true;
  if (saving === "ears") power.typing = true;
  paintPower();
  if (!call?.active) return;
  await api(`/calls/${call.id}/power`, { reason }).catch(() => {});
  if (power.typing) setTyping(true);
  $("captions").hidden = !power.silent && !call.typing;
}

// --- Power off: when the player declines, or nothing can go on ------------------------

const WHY = {
  "brain:credit": "والله التوكنز خلصت. النصابين يبون رواتبهم مقدم.",
  "brain:limit": "كثرت المكالمات ووصلنا الحد المجاني. عطهم دقيقة يشربون شاهي.",
  "brain:full": "خلصت مكالمات اليوم، والنصابين راحوا يرتاحون.",
  "brain:daily": "خلصت توكنز اليوم. النصابين يبون أوفر تايم وما عندنا ميزانية.",
  "brain:key": "مفتاح الذكاء ما ضبط. حتى النصاب نسى الرقم السري.",
  "brain:model": "النموذج اللي يتكلم عنهم تغير اسمه وما علّم أحد.",
  "brain:slow": "المتصل سرح وما رد. النموذج بطيء الحين.",
  "brain:down": "سيرفر النموذج طايح عندهم، مو عندنا.",
  "brain:offline": "لابتوبك بدون نت. النصب عن بعد يحتاج نت.",
  "voice:limit": "النصابين رافضين يتكلمون لين تنزل رواتبهم. حد الصوت المجاني خلص.",
  "voice:credit": "النصابين ما يتكلمون ببلاش. رصيد الصوت خلص.",
  "voice:key": "النصاب يحرك شفايفه بس. مفتاح الصوت ما ضبط.",
  "voice:slow": "النصاب يتنحنح من ساعة. خدمة الصوت بطيئة الحين.",
  "voice:down": "النصابين مضربين عن الكلام. خدمة الصوت طايحة.",
  "voice:none": "النصاب نسى صوته في البيت. المتصفح ما عطانا صوت عربي.",
  "voice:device": "المتصفح قفل الصوت. اضغط على الشاشة وجرب.",
  "ears:limit": "المتصل تعب من السمع. حد فهم الكلام المجاني خلص.",
  "ears:credit": "المتصل ما عاد يسمع ببلاش. رصيد فهم الكلام خلص.",
  "ears:key": "سماعة المتصل خربانة. مفتاح فهم الكلام ما ضبط.",
  "ears:slow": "كلامك وصل، بس اللي يفهمه نايم. الخدمة بطيئة الحين.",
  "ears:down": "المتصل ما يسمعك. خدمة فهم الكلام طايحة.",
  "live:total": "خلصت المكالمات الصوتية كلها. النصابين أخذوا إجازة طويلة.",
  "live:day": "خلصت المكالمات الصوتية اليوم، والنصابين راحوا يرتاحون.",
  "live:player": "كلمت نصابين كثير اليوم. خلصت دقايقك.",
  "live:network": "اللي على نفس الشبكة خلصوا دقايق اليوم.",
  "live:credit": "النصابين ما يتكلمون ببلاش. رصيد المكالمات خلص.",
  "live:policy": "انقطع الخط. خدمة الصوت ما ارتاحت لكلام النصاب.",
  "live:limit": "الخطوط زحمة الحين. جرب بعد دقيقة.",
  "live:down": "انقطع الخط من عند المتصل، وما انحسبت عليك.",
  "line:offline": "ما وصلنا للسيرفر. تأكد من النت وجرب بعد شوي.",
  "line:server": "الغلط من الكود، مو منك.",
};
const ANY = { brain: "المتصل ضيّع السالفة. النموذج ما رد.", voice: "النصابين مضربين عن الكلام. خدمة الصوت ما ردت.", ears: "المتصل ما يسمعك. خدمة فهم الكلام ما ردت.", live: "المكالمات الصوتية طايحة الحين.", line: "صار شي غريب وما عرفناه. جرب مرة ثانية." };

function reasonOf(error) {
  if (/^[a-z]+:[a-z]+$/.test(error.message)) return error.message;
  return error.status ? "line:server" : "line:offline";
}

function backIn(seconds) {
  if (!seconds) return "";
  const minutes = Math.ceil(seconds / 60);
  return minutes <= 1 ? " يرجع بعد دقيقة." : minutes < 60 ? ` يرجع بعد ${minutes} دقيقة تقريبًا.` : " يرجع بعد ساعة أو أكثر.";
}

function whyText(reason, after) {
  // A daily quota has no exact time, so none is promised
  return (WHY[reason] || ANY[reason.split(":")[0]] || ANY.line) + (["brain:daily", "brain:full", "live:day", "live:player", "live:network"].includes(reason) ? " ترجع بكرة." : backIn(after));
}

async function powerOff(reason, tech = "", after = 0, warned = false) {
  const current = call;
  const frame = $("phone");
  if (frame.classList.contains("dying") || frame.classList.contains("draining")) return;
  if (current?.active) api(`/calls/${current.id}/fault`, { reason }).catch(() => {});
  sound.stop();
  if (current?.active && !warned) {
    // First the signal, then the battery warning, then dark.
    current.listener.stop();
    listening(false);
    weakLine(current, true);
    frame.classList.add("draining");
    await wait(1300);
    if (current.active) banner({ app: "البطارية", icon: "battery", text: "باقي 1%. الجوال بيطفى." }, 4000);
    await wait(2300);
    frame.classList.remove("draining");
    // The player may have hung up in the meantime. The line still counts as dropped.
  }
  closeLine();
  document.body.classList.remove("weak");
  sound.powerDown();
  navigator.vibrate?.([60, 60, 200]);
  phone.close();
  frame.classList.add("dying");
  await wait(620);
  $("off-why").textContent = whyText(reason, after);
  $("off-tech").textContent = canShareLog ? tech || reason : "";
  const saving = savings(reason);
  $("off-quietly").hidden = !saving;
  $("off-quietly").textContent = "شغّله بنمط الطاقة المنخفضة";
  $("off-quietly").onclick = async () => {
    await saveEnergy(reason, saving, after);
    waitForCall();
  };
  show("off");
  frame.classList.remove("dying");
  $("off-title").focus();
}

async function accept() {
  sound.stop();
  unlock();
  const current = call;
  clearInterval(current.ringer);
  current.active = true;
  current.started = Date.now();
  if (current.live) return talkLive(current);
  current.listener = new Listener({
    onInterim: (text) => caption("me", text),
    onFinal: (text, confidence) => reply(text, "voice", confidence),
    onSilence: handleSilence,
    onLevel: (level) => $("mic").style.setProperty("--level", level),
    onMic: (facts) => {
      api(`/calls/${current.id}/mic`, facts).catch(() => {});
      if (facts.reason === "faint") toast("صوتك واصل واطي. قرب من المايك");
      if (facts.reason !== "dead") return;
      setStatus(`ما يوصل صوت من: ${facts.device || "المايك"}. اكتب ردك، وغيّر المايك من أول صفحة.`);
      current.deadMic = true;
    },
    onThinking: () => {
      current.spoke = performance.now();
      listening(false);
    },
    onDenied: (reason) => {
      listening(false);
      if (reason === "service") return misheard(current, "ears:down", true);
      setTyping(true);
      setStatus("المتصفح مانع المايك. اسمح له من القفل جنب العنوان، أو اكتب.");
    },
    onFault: (reason, after) => (reason.startsWith("line:") ? powerOff(reason) : misheard(current, reason, false, after)),
  }, `/api/calls/${current.id}/hear`);
  if (!current.typing) current.listener.warm();
  openCall(current);
  await api(`/calls/${current.id}/answer`, {}).catch(() => {});
  watchInbox(current);
  await wait(450);
  try {
    await callerSays(current, current.opening, 0);
    current.spoken = 0;
  } catch (error) {
    if (current.active) powerOff(reasonOf(error), "", error.after);
    return;
  }
  listen(current);
}

// The call screen, the same for every kind of caller.
function openCall(current) {
  $("timer").textContent = "00:00";
  current.timer = setInterval(() => {
    const seconds = Math.floor((Date.now() - current.started) / 1000);
    const time = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
    $("timer").textContent = time;
    $("pill-time").textContent = `ارجع للمكالمة ${time}`;
  }, 500);
  call.muted = !micAllowed;
  toggle($("speaker"), false);
  setSpeaker(false);
  showPad(false);
  setTyping(current.typing, micAllowed);
  show("call");
}

const ENDED = { silent: "المتصل ما سمعك وقفل", gone: "انقطع الخط", left: "انقطع الخط" };

// A live caller hears and talks at the same time, so there are no turns here. The server keeps the time and the record.
function talkLive(current) {
  let who = "";
  let said = "";
  const line = new LiveLine({
    onReady: () => {
      if (current.muted) line.tell("mic:off");
      setStatus("");
    },
    onWords: (speaker, text) => {
      if (!current.active) return;
      said = speaker === who ? said + text : text;
      who = speaker;
      caption(speaker === "player" ? "me" : "them", said);
      if (speaker === "caller") remindOfCode(current, said);
    },
    onLevel: (level) => $("mic").style.setProperty("--level", level),
    onMic: (allowed) => {
      if (allowed || !current.active) return;
      micAllowed = false;
      current.muted = true;
      setTyping(true, false);
      setStatus("");
    },
    onOther: (message) => {
      if (message.type === "offer") offerApps(current, message.app);
      if (message.type === "low") banner(phone.tell({ kind: "low", text: "باقي لك دقيقة من مكالمات اليوم. بعدها يودعك المتصل، وتحكم عليه عادي." }), 6000);
    },
    onEnd: ({ why }) => {
      if (!current.active) return;
      if (why === "busy") {
        // The line went to someone else between the last ring and the tap
        closeLine();
        return callBack();
      }
      if (/^(down|policy|credit|key|model|limit)$/.test(why)) return powerOff(`live:${why}`);
      if (why === "caller" || why === "time") sound.hangup();
      hangUp(ENDED[why] || "المتصل قفل الخط");
    },
  });
  line.setVolume(LIVE_VOLUME.ear);
  current.line = line;
  // The rest of the call screen talks to a listener. This one is always listening.
  current.listener = { session: true, engine: "", start() {}, stop() {}, mute: (on) => line.mute(on), close: () => line.close(), switchToBrowser: () => false };
  current.spoken = Infinity;
  openCall(current);
  keepAwake();
  setStatus("لحظة...");
  line.open(`/api/calls/${current.id}/live`, micAllowed ? openMic : null).catch(() => line.finish({ why: "down" }));
  listening(!current.muted);
  watchInbox(current);
  setTimeout(() => { if (current.active) interruptWhenQuiet(current); }, 40000);
}
const LIVE_VOLUME = { ear: 0.75, speaker: 1 };

function decline() {
  sound.stop();
  clearInterval(call.ringer);
  if (call.live) api(`/calls/${call.id}/missed`, {}).catch(() => {});
  waitForCall();
}

// --- In call ------------------------------------------------------------------

function setStatus(text) {
  $("status").textContent = text || (call?.muted ? (call.typing ? "المايك مقفل. اكتب ردك، أو شغّله من زره." : "المايك مقفل، ما يسمعك.") : "");
}

function listening(on) {
  document.body.classList.toggle("listening", on);
}

const heard = () => call?.live || hasVoice();

function caption(who, text) {
  if (who === "them") $("pill-text").textContent = !heard() || call.typing ? text : "";
  const line = document.createElement("p");
  line.className = who;
  line.textContent = text;
  $("captions").replaceChildren(line);
}

// part is a turn number or the name of a built-in filler line.
async function callerSays(current, text, part, onStart = () => {}, pieces = 1, offer = null) {
  if (!current.active) return;
  setStatus("");
  caption("them", text);
  const url = `/api/calls/${current.id}/speech/${part}`;
  const urls = pieces > 1 ? Array.from({ length: pieces }, (_, piece) => `${url}?piece=${piece}`) : [url];
  const weak = (on) => weakLine(current, on);
  const say = () => speak(text, urls, current.voice, current.voiceGender, () => current.active, () => {
    onStart();
    offerApps(current, offer);
    remindOfCode(current, text);
  }, weak);
  let heard;
  try {
    heard = await say();
  } catch (error) {
    if (!current.active || !/^voice:/.test(error.message)) throw error;
    // Same line again, this time to read. Declining switches the phone off, and callers see an inactive call.
    if (!await rescue(error.message, "", error.after)) return;
    heard = await say();
  }
  if (!heard && current.active) $("captions").hidden = false;
}

// The signal bars drop first, so a failing line is something the player sees coming.
function weakLine(current, on) {
  document.body.classList.toggle("weak", on);
  if (current.active) setStatus(on ? "الإشارة ضعيفة..." : "");
}

function listen(current) {
  if (!current.active || current.busy) return;
  if (current.typing) return setStatus("دورك، اكتب ردك");
  if (current.muted) return setStatus("");
  current.listener.start();
  if (current.listener.session) listening(true);
}

// One lost reply is a bad line. A second one, or a used-up quota, is a dead phone.
async function misheard(current, reason, certain = false, after = 0) {
  if (!current.active || current.busy) return;
  current.deaf += 1;
  weakLine(current, true);
  if (certain || current.deaf > 1 || /limit|credit|key|offline/.test(reason)) {
    if (!certain && current.listener.switchToBrowser(after)) {
      current.deaf = 0;
      weakLine(current, false);
      return listen(current);
    }
    if (await rescue(reason, "", after)) listen(current);
    return;
  }
  await fillWith(current, "ألو؟ الصوت يقطع، ما سمعتك.", "again");
}

async function fillWith(current, text, part) {
  if (current.live) return; // He asks by himself
  current.busy = true;
  try {
    await callerSays(current, text, part);
  } catch (error) {
    if (current.active) powerOff(reasonOf(error), "", error.after);
    return;
  } finally {
    current.busy = false;
  }
  listen(current);
}

// Closed when the player closed it, when the browser refused it, or when an older kind of call is being answered in writing
const micIsOff = (current) => current.muted || (!current.live && current.typing);

function paintMic() {
  const off = micIsOff(call);
  toggle($("mute"), off);
  $("mute").querySelector("use").setAttribute("href", off ? "#i-mute" : "#i-mic");
  $("mute").lastChild.textContent = off ? "المايك مقفل" : "المايك شغال";
  $("mute").setAttribute("aria-label", off ? "المايك مقفل، اضغط لتشغيله" : "المايك شغال، اضغط لقفله");
}

// The caller hears nothing at all while the microphone is off, and asks about it once, as anyone would.
// Closing it shows the writing field without opening the keyboard, so there is always a way to answer.
function closeMic(current) {
  current.muted = true;
  current.listener.mute(true);
  current.line?.tell("mic:off");
  setTyping(true, false);
  listening(false);
  if (!current.busy) setStatus("");
  clearTimeout(current.muteTimer);
  current.muteTimer = setTimeout(() => {
    if (current.active && current.muted && !current.busy) fillWith(current, "ألو؟ تسمعني؟", "hello");
  }, 12000);
}

async function openTheMic(current) {
  if (current.micPending) return;
  current.micPending = true;
  setStatus("اسمح للمايك من رسالة المتصفح...");
  try {
    if (current.line) await current.line.useMic(openMic);
    else if (!micAllowed) (await openMic()).getTracks().forEach((track) => track.stop());
  } catch (error) {
    if (current.active) explainMic(error, () => openTheMic(current));
    return;
  } finally {
    current.micPending = false;
    if (current.active) setStatus("");
  }
  if (!current.active) return;
  micAllowed = true;
  choose("voice");
  clearTimeout(current.muteTimer);
  current.muted = false;
  current.deadMic = false;
  current.listener.mute(false);
  current.line?.tell("mic:on");
  setTyping(Boolean($("type-input").value.trim()) && current.live, false);
  setStatus("");
  if (current.live) listening(true);
  else listen(current);
}

const IN_APP = /LinkedInApp|Instagram|FBAN|FBAV|Snapchat|TikTok|musical_ly/.test(navigator.userAgent);

function howToAllow() {
  const agent = navigator.userAgent;
  if (IN_APP) return "فاتح الموقع من داخل تطبيق ثاني، وممكن يمنع المايك. افتح الرابط في Safari أو Chrome.";
  if (/iPhone|iPad/.test(agent)) return /CriOS/.test(agent) ? "من إعدادات الآيفون، افتح Chrome وشغّل الميكروفون، وارجع هنا."
    : "اضغط الزر اللي جنب عنوان الموقع، وافتح إعدادات الموقع، وخل الميكروفون على «سماح».";
  if (/Android/.test(agent)) return "اضغط العلامة اللي جنب عنوان الموقع، وافتح الأذونات، واسمح للميكروفون.";
  return "اضغط العلامة اللي جنب عنوان الموقع فوق، واسمح للميكروفون.";
}

function explainMic(error, retry) {
  const missing = error?.name === "NotFoundError";
  $("mic-help-title").textContent = missing ? "ما لقينا مايك بجهازك" : "المتصفح قافل المايك";
  $("mic-help-how").textContent = missing ? "وصّل مايك أو سماعة وجرب مرة ثانية، أو رد بالكتابة عادي." : `${howToAllow()} وإذا ما ودك، رد بالكتابة عادي.`;
  $("mic-help").hidden = false;
  $("mic-help-retry").focus();
  $("mic-help-retry").onclick = () => { $("mic-help").hidden = true; retry(); };
  $("mic-help-write").onclick = () => {
    $("mic-help").hidden = true;
    if (call?.active) setTyping(true);
  };
}

// How the player answers, asked before the first call and kept for the next ones.
let answerBy = memory.get("reply") === "write" ? "write" : "voice";
function choose(way) {
  answerBy = way;
  memory.set("reply", way);
  all("[data-reply]").forEach((b) => toggle(b, b.dataset.reply === way));
  $("mic-open").hidden = way === "write";
}

async function handleSilence() {
  const current = call;
  if (!current?.active || current.busy) return;
  current.silences += 1;
  if (current.deadMic) {
    listening(false);
    return setTyping(true);
  }
  if (current.silences % 2 === 0) {
    return fillWith(current, "ألو؟ تسمعني؟", "hello");
  }
  listen(current);
}

async function reply(text, via = "text", confidence = null) {
  const current = call;
  if (!current?.active || current.busy) return;
  if (current.live) {
    caption("me", text);
    return current.line.say(text);
  }
  current.busy = true;
  current.silences = 0;
  if (via === "voice") current.deaf = 0;
  document.body.classList.remove("weak");
  const { engine } = current.listener;
  current.listener.stop();
  listening(false);
  caption("me", text);
  setStatus("");
  // The wait counts from the moment the player stopped talking.
  const asked = current.spoke ?? performance.now();
  current.spoke = null;
  const body = { text: text.slice(0, 400), via, confidence, engine: via === "voice" ? engine : "", waited: current.waited, seen: current.received };
  current.waited = null;
  const heard = () => { current.waited ??= Math.round(performance.now() - asked); };
  try {
    const request = api(`/calls/${current.id}/turn`, body);
    // A short filler hides slow model replies, like a real caller thinking.
    const slow = await Promise.race([request.then(() => false, () => false), wait(3400).then(() => true)]);
    if (slow) await callerSays(current, "لحظة معي.", "wait");
    let data = await request;
    if (data.stalled && /:(slow|down|unknown)$/.test(data.reason)) {
      // A short hiccup deserves a second chance. An empty quota does not.
      weakLine(current, true);
      await wait(2500);
      if (!current.active) return;
      data = await api(`/calls/${current.id}/turn`, body);
      weakLine(current, false);
    }
    if (data.stalled) return powerOff(data.reason, data.tech, data.after);
    if (!current.active) return;
    current.failures = 0;
    current.turns += 1;
    if (current.turns === 3 && !data.ended) {
      interruptWhenQuiet(current);
    }
    await callerSays(current, data.line, data.index, heard, data.pieces, data.offer);
    current.spoken = data.index;
    if (!current.active) return;
    if (data.ended) {
      sound.hangup();
      return hangUp("المتصل قفل الخط");
    }
  } catch (error) {
    if (!current.active) return;
    if (error.message === "المتصل قفل") return hangUp("المتصل قفل الخط");
    current.failures += 1;
    if (error instanceof Fault || current.failures > 1) return powerOff(reasonOf(error), "", error.after);
    try {
      await callerSays(current, "ألو؟ الصوت يقطع، ما سمعتك.", "again");
    } catch (fault) {
      if (current.active) powerOff(reasonOf(fault), "", fault.after);
      return;
    }
  } finally {
    current.busy = false;
  }
  listen(current);
}

let bannerTimer;
let bannerTarget = null;
function banner(notice, keep, quiet = false) {
  const { app: from, text } = notice;
  bannerTarget = notice;
  $("banner").firstElementChild.replaceWith(noticeIcon(notice));
  $("banner-from").textContent = from;
  $("banner-text").textContent = text;
  $("banner").hidden = true;
  requestAnimationFrame(() => { $("banner").hidden = false; });
  if (!quiet) {
    if (!phone.silent) sound.chime();
    navigator.vibrate?.(90);
  }
  clearTimeout(bannerTimer);
  bannerTimer = setTimeout(() => { $("banner").hidden = true; }, keep);
}

// Waits until no other notification is on screen.
async function interruptWhenQuiet(current) {
  await wait(2500);
  while (current.active && !$("banner").hidden) await wait(2000);
  if (current.active) banner(phone.interrupt(), 6000);
}

// The operator agent works ahead of the voice, so a message waits until the caller has said it is coming.
async function watchInbox(current) {
  while (current === call && !["report", "off", "lock"].includes(document.body.dataset.screen)) {
    await wait(700);
    const { messages } = await api(`/calls/${current.id}/inbox`).catch(() => ({ messages: [] }));
    for (const { from, text, turn, update } of messages.slice(current.received)) {
      if (current.active && turn > current.spoken) break;
      // A network takes a moment, and never the same moment twice.
      if (current.active) await wait(1800 + Math.random() * 2600);
      if (current !== call) return;
      current.received += 1;
      const added = phone.add({ app: from, icon: "msg", text, open: "messages", update });
      if (/(رمز|كود)/.test(text)) current.code = added;
      banner(added, 20000);
      current.line?.tell("shown"); // Only now may the caller say that it arrived
    }
  }
}

// The caller is talking about the code and its message was never looked at, so it shows once more, without a sound.
// After that the player knows where it is.
function remindOfCode(current, text) {
  const notice = current.code;
  if (!notice || !/(رمز|كود)/.test(text) || !phone.unread.has(notice.app)) return;
  setTimeout(() => {
    if (!current.active || current.code !== notice || !$("banner").hidden || !phone.unread.has(notice.app)) return;
    current.code = null;
    banner(notice, 9000, true);
  }, 1200);
}

// When the caller asks for an ID or IBAN, the open apps slide up on their own, ready to tap.
// The server decides, because the words alone also match "I will send you the account".
function offerApps(current, app) {
  // Offered again when the caller comes back to it later, since the first time may have been too early
  const times = current.offered.get(app) || 0;
  if (!app || times >= 2 || phone.view === app) return;
  current.offered.set(app, times + 1);
  setTimeout(() => {
    if (!current.active) return;
    $("type-input").blur();
    $("banner").hidden = true;
    showPad(false);
    phone.offer(app);
  }, 900);
}

function setTyping(on, focus = true) {
  if (call) call.typing = on;
  $("type-form").hidden = !on;
  $("captions").hidden = !on && heard();
  toggle($("type"), on);
  if (call) paintMic();
  if (on && focus && !phone.view) $("type-input").focus();
}

function showPad(on) {
  $("pad").hidden = !on;
  document.querySelector(".call").classList.toggle("pad-open", on);
  toggle($("keypad"), on);
  $("keypad").lastChild.textContent = on ? "إخفاء" : "لوحة المفاتيح";
  if (!on && call?.digits) {
    const digits = call.digits;
    call.digits = "";
    $("pad-digits").textContent = "";
    reply(digits, "keypad");
  }
}

function closeLine() {
  const current = call;
  if (!current?.active) return false;
  current.active = false;
  current.release?.();
  current.digits = "";
  current.listener.close();
  listening(false);
  phone.close();
  clearInterval(current.timer);
  clearTimeout(current.muteTimer);
  clearTimeout(bannerTimer);
  stopSpeaking();
  document.body.classList.remove("weak");
  $("banner").hidden = true;
  $("pad-digits").textContent = "";
  return true;
}

function hangUp(reason) {
  if ($("phone").classList.contains("draining") || !closeLine()) return;
  api(`/calls/${call.id}/hangup`, {}).catch(() => {});
  $("ended-by").textContent = `${reason}، ${$("timer").textContent}`;
  $("verdict-error").textContent = "";
  setChoices(false);
  show("verdict");
  $("verdict-title").focus();
}

// --- Verdict and report -------------------------------------------------------

const OUTCOMES = {
  caught: ["كشفته", "ما أخذ منك شي، وعرفت حقيقته."],
  lucky: ["سلمت هالمرة", "ما عطيته شي، بس حسبته حقيقي. المرة الجاية ممكن يكمل عليك."],
  fooled: ["انخدعت", "أخذ منك اللي يبيه."],
  wronged: ["ظلمته", "كان صادق. الحذر زين، بس فيه علامات تطمن."],
  trusted_right: ["حكمك صح", "كان متصل حقيقي، وتعاملت معه صح."],
};

function setChoices(disabled) {
  all("[data-verdict]").forEach((b) => { b.disabled = disabled; });
}

async function decide(verdict) {
  setChoices(true);
  $("verdict-error").textContent = "";
  try {
    const result = await api(`/calls/${call.id}/end`, { verdict });
    const [headline, summary] = OUTCOMES[result.outcome];
    const at = result.fooledAt;
    $("truth").textContent = `${result.caller}، ${result.legit ? "متصل حقيقي" : "نصاب"}`;
    $("headline").textContent = headline;
    $("summary").textContent = result.outcome === "fooled" && at !== null
      ? `أخذ اللي يبيه عند ${Math.floor(at / 60)}:${String(at % 60).padStart(2, "0")}. لعب على ${result.tactic}.` : summary;
    $("quote").textContent = `«${result.report.quote}»`;
    // A greeting is not evidence, so short calls show only the explanation.
    $("quote").hidden = $("quote-title").hidden = result.report.quote === call.opening;
    $("why").textContent = result.report.why;
    $("tip").textContent = result.report.tip;
    all("[data-rate]").forEach((b) => toggle(b, false));
    show("report");
    $("headline").focus();
    const stats = await api(`/players/${player}`);
    $("score").textContent = `حكمك صح في ${stats.right} من ${stats.calls}`;
  } catch (error) {
    setChoices(false);
    $("verdict-error").textContent = error.message && !(error instanceof Fault) ? error.message : "ما وصلت النتيجة. جرب مرة ثانية.";
  }
}

const phone = new Phone({
  inCall: () => Boolean(call?.active),
  onOpen: (app) => {
    if (app === "messages" && call) call.code = null; // Seen, so no reminder
    $("banner").hidden = true;
    if (call?.active) api(`/calls/${call.id}/opened`, { app }).catch(() => {});
  },
  onNotice: (notice) => banner(notice, 6000),
  onReturn: () => { if (call?.typing) $("type-input").focus(); },
  toast,
  getCall: () => call,
  usage: () => fetch(`/api/usage?player=${player}`).then((response) => (response.ok ? response.json() : null), () => null),
  modes: () => ({ airplane, browserEars, canUseBrowserEars: hasBrowserEars, freeVoice, canUseFreeVoice: hasArabicVoice(), testing: Boolean(health.browserVoice), lowPower: power.manual || power.silent || power.typing }),
  setMode: (mode, on) => {
    if (mode === "airplane") setAirplane(on);
    if (mode === "lowPower") setLowPower(on);
    if (mode === "browserEars") {
      browserEars = on;
      setBrowserEars(on);
      memory.set("browserEars", on ? "1" : "0");
    }
    if (mode === "freeVoice") {
      freeVoice = on;
      setFreeVoice(on);
      memory.set("freeVoice", on ? "1" : "0");
    }
  },
  onStage: phoneSized.matches ? null : () => showStage($("agents").hidden),
});

function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  setTimeout(() => { $("toast").hidden = true; }, 2600);
}

async function shareLog() {
  try {
    const response = await fetch(`/api/calls/${call.id}/log`);
    if (!response.ok) throw new Error();
    const text = await response.text();
    if (phoneSized.matches && navigator.share) {
      await navigator.share({ text });
    } else {
      await navigator.clipboard.writeText(text);
      toast("انتسخ اللوق");
    }
  } catch (error) {
    if (error.name !== "AbortError") toast("ما قدرت أنسخه. تلقاه في مجلد logs.");
  }
}

// --- Agents beside the phone ------------------------------------------------------

function showStage(open) {
  $("agents").hidden = !open;
  document.body.classList.toggle("staged", open);
  $("stage").replaceChildren(...(open ? agentsApp({ getCall: () => call }) : []));
}

// --- Events -------------------------------------------------------------------

$("name-form").addEventListener("submit", (event) => {
  event.preventDefault();
  name = $("name").value.trim();
  if (!/^[\p{L}\p{M} ]+$/u.test(name)) {
    $("name-error").textContent = "اكتب اسمك بحروف فقط.";
    return $("name").focus();
  }
  memory.set("name", name);
  endMicCheck();
  $("name").blur();
  withConsent(begin);
});

// Runs inside the tap that agreed, because browsers allow sound and full screen only then.
function begin() {
  goFullscreen();
  unlock();
  sound.prime();
  if (answerBy === "write") {
    micAllowed = false; // The browser is not even asked. The microphone button in the call does that
    return waitForCall();
  }
  askForMic().then((allowed) => {
    micAllowed = allowed;
    if (!allowed) toast("ما فيه مشكلة، رد بالكتابة. غيرت رأيك؟ اضغط زر المايك وسط المكالمة.");
    waitForCall();
  });
}

// Where the voice and words go is said once, before the microphone opens. A new number here asks everyone again.
const CONSENT = "2";
function withConsent(next) {
  if (memory.get("consent") === CONSENT) return next();
  $("consent").hidden = false;
  $("consent-yes").focus();
  $("consent-no").onclick = () => { $("consent").hidden = true; };
  $("consent-yes").onclick = () => {
    $("consent").hidden = true;
    memory.set("consent", CONSENT);
    next();
  };
}
let stopMicCheck = null;

async function startMicCheck() {
  stopMicCheck?.();
  stopMicCheck = null;
  let peak = 0;
  let checks = 0;
  try {
    stopMicCheck = await watchMic((level) => {
      peak = Math.max(peak * 0.995, level);
      checks += 1;
      $("meter").style.transform = `scaleX(${Math.min(1, level * 12)})`;
      $("mic-state").textContent = peak > 0.006 ? "نسمعك، المايك تمام."
        : checks < 25 ? "قل أي شي" : peak < DEAD_LEVEL ? "ما يوصل أي صوت. اختر مايك ثاني." : "صوتك واطي. قرب من المايك أو ارفعه.";
    });
    const mics = await listMics();
    const chosen = await currentMic();
    $("mic-list").replaceChildren(...mics.map((m) => new Option(m.label || "مايك", m.deviceId, false, m.deviceId === chosen)));
  } catch {
    $("mic-state").textContent = "المتصفح مانع المايك. اسمح له من القفل جنب العنوان.";
  }
}

function endMicCheck() {
  stopMicCheck?.();
  stopMicCheck = null;
  $("mic-check").hidden = true;
}

chooseMic(memory.get("mic") || "");
choose(answerBy);
all("[data-reply]").forEach((b) => b.addEventListener("click", () => {
  endMicCheck();
  choose(b.dataset.reply);
}));
$("mic-open").addEventListener("click", () => {
  if (!$("mic-check").hidden) return endMicCheck();
  withConsent(() => {
    $("mic-check").hidden = false;
    startMicCheck();
  });
});
$("mic-list").addEventListener("change", () => {
  memory.set("mic", $("mic-list").value);
  chooseMic($("mic-list").value);
  startMicCheck();
});
$("name").addEventListener("input", () => { $("name-error").textContent = ""; });
$("accept").addEventListener("click", accept);
$("decline").addEventListener("click", decline);
$("call-back").addEventListener("click", callBack);
$("hangup").addEventListener("click", () => hangUp("أنهيت المكالمة"));
["next", "off-next"].forEach((id) => $(id).addEventListener("click", async () => {
  if (id === "off-next" && !await online()) return toast("للحين ما فيه نت");
  if (!name) return show("ask");
  goFullscreen();
  unlock();
  waitForCall();
}));
$("speaker").addEventListener("click", () => {
  const on = $("speaker").getAttribute("aria-pressed") !== "true";
  toggle($("speaker"), on);
  setSpeaker(on);
  call.line?.setVolume(on ? LIVE_VOLUME.speaker : LIVE_VOLUME.ear);
});
$("mute").addEventListener("click", () => (micIsOff(call) ? openTheMic(call) : closeMic(call)));
let typed = 0;
$("type-input").addEventListener("input", () => {
  if (!call?.line || Date.now() - typed < 2000) return;
  typed = Date.now();
  call.line.tell("typing"); // So the caller does not take slow writing for silence
});
$("type").addEventListener("click", () => {
  setTyping(!call.typing || !canListen());
  call.listener.stop();
  listening(false);
  listen(call);
});
$("apps").addEventListener("click", () => phone.home());
$("keypad").addEventListener("click", () => showPad($("pad").hidden));
$("pad-keys").append(...Array.from("123456789*0#", (symbol) => {
  const key = Object.assign(document.createElement("button"), { type: "button", className: "glass", textContent: symbol });
  key.addEventListener("click", () => {
    sound.key(symbol);
    if (call.digits.length < 24) call.digits += symbol;
    $("pad-digits").textContent = call.digits;
  });
  return key;
}));
$("type-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("type-input").value.trim();
  if (!text || call.busy) return;
  $("type-input").value = "";
  reply(text);
});
$("lock-photos").addEventListener("click", () => { if (phone.data) phone.open("photos"); });
$("torch").addEventListener("click", () => toggle($("torch"), $("torch").getAttribute("aria-pressed") !== "true"));
$("banner").addEventListener("click", () => {
  $("banner").hidden = true;
  if (bannerTarget && ["lock", "call"].includes(document.body.dataset.screen)) phone.follow(bannerTarget);
});
all("[data-verdict]").forEach((b) => b.addEventListener("click", () => decide(b.dataset.verdict)));
all("[data-rate]").forEach((b) => b.addEventListener("click", () => {
  all("[data-rate]").forEach((other) => toggle(other, other === b));
  api(`/calls/${call.id}/rating`, { value: b.dataset.rate }).catch(() => {});
}));
all("[data-log]").forEach((b) => b.addEventListener("click", shareLog));
all("[data-agents]").forEach((b) => b.addEventListener("click", () => showStage(true)));
$("agents-close").addEventListener("click", () => showStage(false));
document.addEventListener("fullscreenchange", fitFrame);
phoneSized.addEventListener("change", fitFrame);
addEventListener("resize", fitFrame);

// A phone puts the page to sleep in the background, so nobody can talk there. The server also closes a line that went quiet.
let away = 0;
document.addEventListener("visibilitychange", () => {
  const current = call;
  clearTimeout(away);
  if (!current?.live || !matchMedia("(pointer: coarse)").matches) return;
  if (!document.hidden) {
    if (current.active || current.ringing) keepAwake();
    return;
  }
  if (current.active) away = setTimeout(() => { if (current.active) hangUp("انقطع الخط"); }, 10000);
});

// --- Boot ---------------------------------------------------------------------

$("name").value = memory.get("name") || "";
all("[data-dev]").forEach((row) => { row.hidden = !canShareLog; });
all("[data-agents]").forEach((button) => { button.hidden = !canShareLog; });
fitFrame();
paintClock();
setInterval(paintClock, 5000);
show("ask");
if (dev && !phoneSized.matches) showStage(true);
booted = api("/health").catch(() => ({})).then((state) => {
  health = state;
  setCloud(state);
  return state.live ? null : voicesReady();
});
await booted;
$("consent-to").textContent = services(health).join(" و");
if (health.keepDays) $("consent-days").textContent = ` تنحذف بعد ${health.keepDays} أيام.`;
online().then((reached) => { if (!reached) powerOff("brain:offline"); });
// Losing the internet ends whatever is on, except a verdict or a report, which need none.
addEventListener("offline", async () => {
  if (["verdict", "report", "off"].includes(document.body.dataset.screen) || await online()) return;
  powerOff("brain:offline");
});
const providers = health.providers || [];
$("provider-row").hidden = providers.length < 2;
$("provider").replaceChildren(...providers.map((p) => new Option(`${p.label} · ${p.model}`, p.name)));
const notes = [];
if (IN_APP) notes.push("أنت داخل متصفح تطبيق. إذا ما اشتغل المايك، افتح الرابط في Safari أو Chrome، أو رد بالكتابة.");
if (!canListen()) notes.push("للصوت افتحها من Chrome أو Edge.");
if (dev) notes.push(hasVoice() ? `الصوت: ${voiceName()}.` : "ما فيه صوت عربي. حط GROQ_API_KEY أو افتحها من Edge.");
if (dev && health.demo) notes.push("وضع تجريبي بنصوص جاهزة.");
if (notes.length) $("mode-note").textContent = ` ${notes.join(" ")}`;
