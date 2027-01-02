// The live call trial, on the computer running the server. Shows who the caller was and what the call cost.
import { LiveLine } from "./live-line.js";

const $ = (id) => document.getElementById(id);

const WHY = {
  key: "مفتاح OpenAI ناقص أو غلط. قفل البرنامج وشغله من جديد بـ --live.",
  credit: "رصيد OpenAI خلص أو ما انشحن للحين.",
  model: "حسابك في OpenAI ما يقدر يستخدم هذا النموذج.",
  voice: "هذا الصوت للحين ما جهز. انتظر دقيقة وجرب مرة ثانية.",
  gender: "هذي القصة ما فيها متصل يناسب هذا الصوت، ولد أو بنت. غيّر القصة أو الصوت.",
  limit: "وصلت حد OpenAI. جرب بعد دقيقة.",
  policy: "OpenAI وقف الكلام لأنه شافه مخالف. علمني أي قصة كانت.",
  down: "انقطع الاتصال مع OpenAI.",
  mic: "ما قدرت أوصل للمايك. اسمح له من القفل جنب العنوان.",
};

const SAVED = "meen-maay-trials";
const KEPT = 20;

let line = null;
let record = null; // The call in progress, as lines of { at, who, text }
let trials = [];
try {
  trials = JSON.parse(localStorage.getItem(SAVED)) || [];
} catch { /* A private window or a damaged entry starts an empty log */ }

// Kept after every line, so closing the page in the middle of a call loses nothing.
function note(who, text) {
  if (!record) return;
  const last = record.lines.at(-1);
  if (last?.who === who && who !== "note") last.text += text;
  else record.lines.push({ at: (Date.now() - record.began) / 1000, who, text });
  try {
    localStorage.setItem(SAVED, JSON.stringify(trials));
  } catch { /* The log still works until the page closes */ }
}

function report() {
  const names = { caller: "المتصل", player: "اللاعب", note: "ملاحظة" };
  return trials.map((trial, index) => [
    `## مكالمة ${index + 1}، ${new Date(trial.began).toLocaleString("en-GB")}`,
    `القصة: ${trial.story}. الصوت: ${trial.voice}`,
    ...trial.lines.map(({ at, who, text }) => `[${at.toFixed(1)}s] ${names[who]}: ${text.trim()}`),
  ].join("\n")).join("\n\n");
}

function words(who, text) {
  const last = $("words").lastElementChild;
  const row = last?.className === who ? last : $("words").appendChild(Object.assign(document.createElement("p"), { className: who }));
  row.textContent += text;
  note(who, text);
}

function done(text) {
  note("note", text);
  line = record = null;
  $("copy").hidden = false;
  $("talk").hidden = true;
  $("setup").hidden = false;
  $("result").textContent = text;
}

$("setup").addEventListener("submit", (event) => {
  event.preventDefault();
  if (line) return;
  $("words").replaceChildren();
  $("result").textContent = "";
  $("sms").hidden = true;
  $("state").textContent = "يتصل...";
  $("setup").hidden = true;
  $("talk").hidden = false;
  let problem = "";
  const chosen = (id) => $(id).selectedOptions[0].textContent;
  record = { began: Date.now(), story: chosen("story"), voice: chosen("voice"), lines: [] };
  trials = [...trials, record].slice(-KEPT);
  const current = new LiveLine({
    onReady: ({ caller, voice }) => {
      $("state").textContent = `معك ${caller}. الصوت: ${voice}`;
      note("note", `رد ${caller}، بصوت ${voice}`);
    },
    onGap: (ms) => note("note", `فجوة ${ms} مللي ثانية في صوت المتصل`),
    onCut: () => note("note", "اللاعب قاطع، فسكت المتصل"),
    onWords: words,
    onLevel: (level) => { $("level").value = level; },
    onMic: (allowed) => {
      if (allowed) return;
      current.close();
      done(WHY.mic);
    },
    onOther: (message) => {
      if (message.type === "error") problem = [WHY[message.reason] || WHY.down, message.detail].filter(Boolean).join(" ");
      if (message.type !== "sms") return;
      note("note", `وصلت رسالة من ${message.from}: ${message.text}`);
      $("sms").textContent = `${message.from}\n${message.text}`;
      $("sms").hidden = false;
    },
    onEnd: (message) => {
      const truth = message.seconds ? `كان ${message.legit ? "صادق" : "نصاب"}. ${message.giveaway} المكالمة ${message.seconds} ثانية، وكلفت حوالي ${message.cost} دولار.` : "";
      done([problem, truth].filter(Boolean).join(" ") || WHY.down);
    },
  });
  line = current;
  const asked = new URLSearchParams({ name: $("name").value, voice: $("voice").value, story: $("story").value });
  current.open(`/api/live?${asked}`, () => navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }));
});
$("stop").addEventListener("click", () => line?.tell("hangup"));

$("copy").hidden = !trials.length;
$("copy").addEventListener("click", async () => {
  await navigator.clipboard.writeText(report());
  $("copy").textContent = "انتسخ، الصقه في المحادثة";
  setTimeout(() => { $("copy").textContent = "انسخ السجل"; }, 3000);
});

fetch("/api/voices").then((response) => response.json()).then(({ voices }) => {
  const groups = { "أصوات صنعناها": (v) => v.made, "رجال": (v) => !v.made && !v.female, "نساء": (v) => !v.made && v.female };
  for (const [label, fits] of Object.entries(groups)) {
    const group = Object.assign(document.createElement("optgroup"), { label });
    group.append(...voices.filter(fits).map((v) => new Option(v.made ? v.label : `${v.name}، ${v.label}`, v.name)));
    $("voice").append(group);
  }
}).catch(() => {});
