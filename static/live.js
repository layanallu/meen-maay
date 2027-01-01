// The live call trial. Both directions stay open the whole time, so either side can cut in.

const $ = (id) => document.getElementById(id);
const RATE = 24000;
const PIECE = 0.04; // Seconds in each microphone piece
const SPEECH = 0.35; // A cough or a door is shorter than this, a sentence is longer

const WHY = {
  key: "مفتاح OpenAI ناقص أو غلط. قفل البرنامج وشغله من جديد بـ --live.",
  credit: "رصيد OpenAI خلص أو ما انشحن للحين.",
  model: "حسابك في OpenAI ما يقدر يستخدم هذا النموذج.",
  limit: "وصلت حد OpenAI. جرب بعد دقيقة.",
  policy: "OpenAI وقف الكلام لأنه شافه مخالف. علمني أي قصة كانت.",
  down: "انقطع الاتصال مع OpenAI.",
  mic: "ما قدرت أوصل للمايك. اسمح له من القفل جنب العنوان.",
};

let call = null;

function words(who, text) {
  const last = $("words").lastElementChild;
  const line = last?.className === who ? last : $("words").appendChild(Object.assign(document.createElement("p"), { className: who }));
  line.textContent += text;
}

// The caller gets quieter while the player makes a sound, and stops only when it turns out to be speech.
export function ducker(floor = 0.004) {
  let loud = 0;
  let quiet = 0;
  return (level, talking) => {
    const voice = level > Math.max(0.012, floor * 3);
    if (!voice) floor = floor * 0.95 + level * 0.05;
    loud = voice ? loud + PIECE : quiet > 0.2 ? 0 : loud;
    quiet = voice ? 0 : quiet + PIECE;
    if (!talking || quiet > 0.2) return "full";
    return loud >= SPEECH ? "stop" : loud >= 0.08 ? "soft" : "full";
  };
}

function play(current, data) {
  const samples = new Int16Array(data);
  const buffer = current.audio.createBuffer(1, samples.length, RATE);
  buffer.getChannelData(0).set(Float32Array.from(samples, (value) => value / 32768));
  const source = current.audio.createBufferSource();
  source.buffer = buffer;
  source.connect(current.gain);
  current.next = Math.max(current.next, current.audio.currentTime + 0.06);
  source.start(current.next);
  current.next += buffer.duration;
  current.queue.add(source);
  source.onended = () => current.queue.delete(source);
}

function heard(current, { audio, level }) {
  $("level").value = level;
  if (current.socket.readyState === WebSocket.OPEN && current.ready) current.socket.send(audio);
  const now = current.audio.currentTime;
  const mode = current.duck(level, current.next > now);
  current.gain.gain.setTargetAtTime(mode === "full" ? 1 : 0.3, now, 0.04);
  // The model decides by itself when to stop. Anything it had already sent would still play over the player.
  if (mode === "stop" && current.next - now > 0.5) {
    current.queue.forEach((source) => source.stop());
    current.queue.clear();
    current.next = now;
  }
}

function finish(text = "") {
  const current = call;
  if (!current) return;
  call = null;
  current.stream?.getTracks().forEach((track) => track.stop());
  current.socket?.close();
  current.audio.close();
  $("talk").hidden = true;
  $("setup").hidden = false;
  if (text) $("result").textContent = text;
}

async function begin(event) {
  event.preventDefault();
  if (call) return;
  const current = { audio: new AudioContext({ sampleRate: RATE }), next: 0, queue: new Set(), duck: ducker(), ready: false };
  call = current;
  $("words").replaceChildren();
  $("result").textContent = "";
  $("sms").hidden = true;
  $("state").textContent = "يتصل...";
  $("setup").hidden = true;
  $("talk").hidden = false;
  current.gain = current.audio.createGain();
  current.gain.connect(current.audio.destination);
  try {
    current.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    await current.audio.audioWorklet.addModule("live-mic.js");
  } catch {
    return finish(WHY.mic);
  }
  if (call !== current) return current.stream.getTracks().forEach((track) => track.stop());
  const mic = new AudioWorkletNode(current.audio, "mic", { numberOfOutputs: 0 });
  current.audio.createMediaStreamSource(current.stream).connect(mic);
  const asked = new URLSearchParams({ name: $("name").value, voice: $("voice").value, story: $("story").value });
  current.socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live?${asked}`);
  current.socket.binaryType = "arraybuffer";
  mic.port.onmessage = ({ data }) => { if (call === current) heard(current, data); };
  current.socket.onmessage = ({ data }) => {
    if (call !== current) return;
    if (data instanceof ArrayBuffer) return play(current, data);
    const message = JSON.parse(data);
    if (message.type === "ready") {
      current.ready = true;
      $("state").textContent = `معك ${message.caller}. الصوت: ${message.voice}`;
    }
    if (message.type === "words") words(message.who, message.text);
    if (message.type === "sms") {
      $("sms").textContent = `${message.from}\n${message.text}`;
      $("sms").hidden = false;
    }
    if (message.type === "error") current.problem = WHY[message.reason] || WHY.down;
    if (message.type === "end") {
      const truth = message.seconds ? `كان ${message.legit ? "صادق" : "نصاب"}. ${message.giveaway} المكالمة ${message.seconds} ثانية، وكلفت حوالي ${message.cost} دولار.` : "";
      finish([current.problem, truth].filter(Boolean).join(" ") || WHY.down);
    }
  };
  current.socket.onclose = () => { if (call === current) finish(current.problem || WHY.down); };
}

$("setup").addEventListener("submit", begin);
$("stop").addEventListener("click", () => {
  if (call?.socket?.readyState === WebSocket.OPEN) call.socket.send("hangup");
  else finish();
});
