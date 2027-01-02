// The live call trial, on the computer running the server. Shows who the caller was and what the call cost.
import { LiveLine } from "./live-line.js";

const $ = (id) => document.getElementById(id);

const WHY = {
  key: "مفتاح OpenAI ناقص أو غلط. قفل البرنامج وشغله من جديد بـ --live.",
  credit: "رصيد OpenAI خلص أو ما انشحن للحين.",
  model: "حسابك في OpenAI ما يقدر يستخدم هذا النموذج.",
  limit: "وصلت حد OpenAI. جرب بعد دقيقة.",
  policy: "OpenAI وقف الكلام لأنه شافه مخالف. علمني أي قصة كانت.",
  down: "انقطع الاتصال مع OpenAI.",
  mic: "ما قدرت أوصل للمايك. اسمح له من القفل جنب العنوان.",
};

let line = null;

function words(who, text) {
  const last = $("words").lastElementChild;
  const row = last?.className === who ? last : $("words").appendChild(Object.assign(document.createElement("p"), { className: who }));
  row.textContent += text;
}

function done(text) {
  line = null;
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
  const current = new LiveLine({
    onReady: ({ caller, voice }) => { $("state").textContent = `معك ${caller}. الصوت: ${voice}`; },
    onWords: words,
    onLevel: (level) => { $("level").value = level; },
    onMic: (allowed) => {
      if (allowed) return;
      current.close();
      done(WHY.mic);
    },
    onOther: (message) => {
      if (message.type === "error") problem = WHY[message.reason] || WHY.down;
      if (message.type !== "sms") return;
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
