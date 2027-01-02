// Every voice says the same sentence, and the host keeps or drops it.
const $ = (id) => document.getElementById(id);
const SAVED = "meen-maay-voices";
const WHY = {
  key: "مفتاح OpenAI ناقص أو غلط.", credit: "رصيد OpenAI خلص.", voice: "هذا الصوت للحين ينصنع. ارجع له بعد دقيقة.",
  model: "OpenAI ما قبل هذا الصوت.", limit: "وصلت حد OpenAI. انتظر دقيقة.", down: "ما رد علينا OpenAI. جرب مرة ثانية.",
};
const player = new Audio();
const loaded = new Map();
let choices = {};
try {
  choices = JSON.parse(localStorage.getItem(SAVED)) || {};
} catch { /* Starts without choices */ }
let voices = [];
let turn = 0; // A new tap ends whatever was playing

// The reason comes first, then what OpenAI itself said, if it said anything
function why(voice, message) {
  const [code, ...said] = message.split(" ");
  if (said.length) return `${voice.label}: OpenAI ما رضي يصنع هذا الصوت. ${said.join(" ")}`;
  return `${voice.label}: ${WHY[code] || WHY.down}`;
}

const row = (name) => document.querySelector(`[data-voice="${name}"]`);

function sound(name) {
  if (!loaded.has(name)) {
    const asked = fetch(`/api/voices/${name}`).then(async (response) => {
      if (response.ok) return URL.createObjectURL(await response.blob());
      throw new Error((await response.json()).detail);
    });
    asked.catch(() => loaded.delete(name)); // The next tap asks again
    loaded.set(name, asked);
  }
  return loaded.get(name);
}

async function play(voice, mine) {
  document.querySelectorAll(".voice.on").forEach((item) => item.classList.remove("on"));
  const item = row(voice.name);
  item.classList.add("on");
  item.scrollIntoView({ block: "nearest" });
  $("state").textContent = `${voice.label}، لحظة...`;
  try {
    player.src = await sound(voice.name);
    if (mine !== turn) return;
    $("state").textContent = `تسمع الحين: ${voice.label}`;
    await new Promise((resolve, reject) => {
      player.onended = player.onpause = resolve;
      player.onerror = () => reject(new Error("down"));
      player.play().catch(reject);
    });
    if (mine === turn) $("state").textContent = "";
  } catch (error) {
    if (mine === turn) $("state").textContent = why(voice, error.message);
    if (mine === turn) await new Promise((resolve) => setTimeout(resolve, 1200));
  } finally {
    item.classList.remove("on");
  }
}

function stop() {
  turn += 1;
  player.pause();
  $("all").textContent = "شغّلهم ورا بعض";
  return turn;
}

function choose(name, choice) {
  if (choices[name] === choice) delete choices[name];
  else choices[name] = choice;
  localStorage.setItem(SAVED, JSON.stringify(choices));
  paint(name);
}

function paint(name) {
  row(name).querySelectorAll("[data-choice]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.choice === choices[name])));
  row(name).classList.toggle("out", choices[name] === "out");
}

function build(voice) {
  const item = Object.assign(document.createElement("div"), { className: "voice" });
  item.dataset.voice = voice.name;
  const button = (text, act, data = {}) => {
    const made = Object.assign(document.createElement("button"), { type: "button", textContent: text, onclick: act });
    Object.assign(made.dataset, data);
    return made;
  };
  const listen = button("اسمع", () => play(voice, stop()));
  listen.className = "listen";
  listen.setAttribute("aria-label", `اسمع ${voice.label} ${voice.name}`);
  const title = document.createElement("span");
  title.append(voice.made ? voice.label : voice.name);
  if (!voice.made) title.append(Object.assign(document.createElement("small"), { textContent: `أصله ${voice.label}` }));
  item.append(listen, title, button("يبقى", () => choose(voice.name, "keep"), { choice: "keep" }), button("يطلع", () => choose(voice.name, "out"), { choice: "out" }));
  return item;
}

$("all").addEventListener("click", async () => {
  if ($("all").textContent === "وقّف") return stop();
  const mine = stop();
  $("all").textContent = "وقّف";
  const list = voices.filter((voice) => !choices[voice.name]); // What was already judged is not played again
  for (const [index, voice] of list.entries()) {
    if (list[index + 1]) sound(voice.name).catch(() => {}).then(() => mine === turn && sound(list[index + 1].name).catch(() => {}));
    await play(voice, mine);
    if (mine !== turn) return;
    await new Promise((resolve) => setTimeout(resolve, 700));
    if (mine !== turn) return;
  }
  stop();
});

$("copy").addEventListener("click", async () => {
  const named = (choice) => voices.filter((voice) => choices[voice.name] === choice).map((voice) => `${voice.name} (${voice.label})`).join("، ") || "ولا واحد";
  await navigator.clipboard.writeText(`يبقى: ${named("keep")}\nيطلع: ${named("out")}`);
  $("copy").textContent = "انتسخ، الصقه في المحادثة";
  setTimeout(() => { $("copy").textContent = "انسخ اختياري"; }, 3000);
});

fetch("/api/voices").then((response) => response.json()).then((data) => {
  voices = data.voices;
  const groups = {
    "رجال، أصوات صنعناها": (v) => v.made && !v.female, "نساء، أصوات صنعناها": (v) => v.made && v.female,
    "رجال، جاهزين من OpenAI": (v) => !v.made && !v.female, "نساء، جاهزات من OpenAI": (v) => !v.made && v.female,
  };
  const ordered = [];
  for (const [label, fits] of Object.entries(groups)) {
    const list = voices.filter(fits);
    ordered.push(...list);
    $("voices").append(Object.assign(document.createElement("h2"), { textContent: label }), ...list.map(build));
  }
  voices = ordered;
  voices.forEach((voice) => paint(voice.name));
}).catch(() => { $("state").textContent = "ما فتحت القائمة. حدّث الصفحة."; });
