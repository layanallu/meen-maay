// Sound layer: caller voice, microphone and phone tones.
// Voice order: cloud voice, then captions. On the machine running the server, a browser voice can stand in for testing.

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const synth = window.speechSynthesis;
const cloud = { tts: false, stt: false };
let browserVoice = false; // Never for players who arrive through a link

let shared = null;
function context() {
  shared ??= new (window.AudioContext || window.webkitAudioContext)();
  return shared;
}

export function setCloud({ tts, stt, browserVoice: allowed }) {
  cloud.tts = Boolean(tts);
  cloud.stt = Boolean(stt);
  browserVoice = Boolean(allowed);
}

// Earpiece is quieter than speaker, as on a real phone.
let volume = 0.6;
let output = null;
export function setSpeaker(on) {
  volume = on ? 1 : 0.6;
  if (output) output.gain.value = volume * 1.6;
}

// --- Voices -------------------------------------------------------------------

const rank = (voice) => 2 * voice.lang.includes("SA") + /natural/i.test(voice.name);

function arabicVoices() {
  const reachable = (v) => v.localService || (navigator.onLine && Date.now() > networkVoicesOut);
  const voices = synth && browserVoice ? synth.getVoices().filter((v) => v.lang.toLowerCase().startsWith("ar") && reachable(v)) : [];
  return voices.sort((a, b) => rank(b) - rank(a));
}

// Edge loads its online voices after the page, and later still on a busy computer.
export async function voicesReady(limit = 1200) {
  const until = Date.now() + limit;
  while (synth && browserVoice && !arabicVoices().length && Date.now() < until) await new Promise((resolve) => setTimeout(resolve, 150));
}

const FEMALE = /female|zariyah|laila|layla|salma|hoda|amina|mariam|fatima|أنثى/i;
const MALE = /\bmale|hamed|maged|majed|tarik|naayf|shakir|ذكر/i;

function pickVoice(gender) {
  const voices = arabicVoices();
  const wanted = gender === "female" ? FEMALE : MALE;
  return voices.find((v) => wanted.test(v.name)) || voices[0] || null;
}

// While testing, a browser voice covers for the cloud voice until it is back.
let restUntil = 0;
let captionsOnly = false; // Low power: the caller is read, not heard
let earsRestUntil = 0;
let networkVoicesOut = 0; // Online browser voices fail with the internet, local ones do not
let freeVoiceOnly = false; // The player saves the cloud quota on purpose
export function setFreeVoice(on) {
  freeVoiceOnly = on;
}
export function setCaptionsOnly(on) {
  captionsOnly = on;
}

export function restCloudVoice(seconds) {
  if (!hasArabicVoice()) return false;
  restUntil = Date.now() + (seconds || 120) * 1000;
  return true;
}

function engine() {
  if (captionsOnly) return "none";
  if (cloud.tts && !(freeVoiceOnly && browserVoice) && Date.now() >= restUntil) return "cloud";
  return arabicVoices().length ? "browser" : "none";
}

export const hasVoice = () => engine() !== "none";
export function voiceName() {
  return { browser: pickVoice("male")?.name || "", cloud: "Groq Orpheus Saudi", none: "" }[engine()];
}

// Must run inside a tap so mobile browsers allow later playback.
export function unlock() {
  context().resume();
  if (!synth) return;
  const blank = new SpeechSynthesisUtterance(" ");
  blank.volume = 0;
  synth.speak(blank);
}

let playing = null;

// A failure with a short code such as "voice:limit", which the interface explains to the player.
export class Fault extends Error {
  after = 0; // Seconds until the service is back, when known
}

export const usesCloudVoice = () => engine() === "cloud";
export const hasArabicVoice = () => arabicVoices().length > 0;

async function faultFrom(response, service) {
  const { detail } = await response.json().catch(() => ({}));
  const fault = new Fault(/^[a-z]+:[a-z]+$/.test(detail) ? detail : `${service}:down`);
  fault.after = Number(response.headers.get("retry-after")) || 0;
  return fault;
}

async function load(url, onWeak) {
  const ask = () => fetch(url, { signal: AbortSignal.timeout(30000) })
    .catch((error) => { throw new Fault(error.name === "TimeoutError" ? "voice:slow" : "line:offline"); });
  let response = await ask();
  const pause = Number(response.headers.get("retry-after"));
  if (response.status === 503 && pause > 0 && pause <= 15) {
    // The per-minute voice limit clears by itself. Wait it out as a weak line instead of losing the voice.
    onWeak(true);
    await new Promise((resolve) => setTimeout(resolve, pause * 1000 + 300));
    if (stopped) throw new Fault("voice:limit");
    response = await ask();
    onWeak(false);
  }
  if (!response.ok) throw await faultFrom(response, "voice");
  return context().decodeAudioData(await response.arrayBuffer());
}

// Long lines come in two parts. Both load at once, and the first plays while the second is still being made.
async function playCloud(urls, onStart, onWeak) {
  const parts = urls.map((url) => load(url, onWeak));
  parts.forEach((part) => part.catch(() => {}));
  for (const [index, part] of parts.entries()) {
    const buffer = await part;
    if (stopped) return;
    await playBuffer(buffer, index ? () => {} : onStart);
  }
}

let stopped = false;

// Seconds until the last audible sound. Generated lines often end in silence that eats the player's first word.
function spokenLength(buffer) {
  const samples = buffer.getChannelData(0);
  let last = samples.length - 1;
  while (last > 0 && Math.abs(samples[last]) < 0.012) last -= 1;
  return Math.min(buffer.duration, last / buffer.sampleRate + 0.06);
}

async function playBuffer(buffer, onStart) {
  // Another app or a new headset can suspend sound. Without this check the line would vanish silently.
  await Promise.race([context().resume(), new Promise((resolve) => setTimeout(resolve, 1500))]);
  if (context().state !== "running") throw new Fault("voice:device");
  // Phone lines carry roughly 300 to 3400 Hz, which also makes the voice sound like a real call.
  const source = context().createBufferSource();
  const low = context().createBiquadFilter();
  const high = context().createBiquadFilter();
  output = context().createGain();
  source.buffer = buffer;
  Object.assign(low, { type: "highpass" }).frequency.value = 280;
  Object.assign(high, { type: "lowpass" }).frequency.value = 3600;
  output.gain.value = volume * 1.6;
  source.connect(low).connect(high).connect(output).connect(context().destination);
  onStart();
  await new Promise((resolve) => {
    playing = { stop: () => { source.onended = null; source.stop(); resolve(); } };
    source.onended = resolve;
    setTimeout(resolve, buffer.duration * 1000 + 2500);
    source.start();
    setTimeout(resolve, spokenLength(buffer) * 1000);
  });
  playing = null;
}

async function playBrowser(text, style, gender, onStart) {
  try {
    await sayInBrowser(text, style, gender, onStart);
  } catch (error) {
    if (error.message !== "voice:down") throw error;
    // Edge sometimes swallows a line without an error. The second try usually plays.
    try {
      await sayInBrowser(text, style, gender, onStart);
    } catch (again) {
      networkVoicesOut = Date.now() + 15000;
      throw again;
    }
  }
}

function sayInBrowser(text, { pitch = 1, rate = 1 }, gender, onStart) {
  const readingTime = 900 + text.length * 75;
  const voice = captionsOnly ? null : pickVoice(gender);
  if (!voice) {
    onStart();
    return new Promise((resolve) => setTimeout(resolve, Math.min(readingTime, 6000)));
  }
  return new Promise((resolve, reject) => {
    const utterance = new SpeechSynthesisUtterance(text);
    Object.assign(utterance, { voice, lang: voice.lang, pitch, rate, volume });
    // Some browsers drop the end event, so a deadline keeps the call moving.
    const deadline = setTimeout(resolve, readingTime * 2 + 2000);
    let started = false;
    const silent = setTimeout(() => fail("voice:down"), 5000);
    const fail = (reason) => {
      if (started) return;
      clearTimeout(deadline);
      clearTimeout(silent);
      synth.cancel();
      reject(new Fault(reason));
    };
    utterance.onstart = () => {
      started = true;
      clearTimeout(silent);
      onStart();
    };
    // The end event comes late for online voices, so listening starts from the last word instead.
    const lastWord = text.trimEnd().lastIndexOf(" ") + 1;
    utterance.onboundary = (event) => {
      if (event.name === "word" && event.charIndex >= lastWord) setTimeout(resolve, 260 + (text.length - lastWord) * 70);
    };
    utterance.onend = () => {
      clearTimeout(deadline);
      clearTimeout(silent);
      resolve();
    };
    utterance.onerror = (event) => {
      if (started || /cancel|interrupt/.test(event.error)) return utterance.onend();
      fail(event.error === "network" ? "voice:offline" : "voice:down");
    };
    synth.speak(utterance);
  });
}

// Returns false when the line could only be shown, not heard. Throws a Fault when the cloud voice fails.
export async function speak(text, urls, style, gender, alive, onStart, onWeak = () => {}) {
  if (engine() === "cloud") {
    stopped = false;
    try {
      await playCloud(urls, () => {
        if (!alive()) throw new Error("ended");
        onStart();
      }, onWeak);
      return true;
    } catch (error) {
      if (!alive()) return true;
      const fault = error instanceof Fault ? error : new Fault("voice:down");
      if (!fault.message.startsWith("voice:")) throw fault;
      await voicesReady();
      if (!restCloudVoice(fault.after)) throw fault;
    }
  }
  const audible = engine() !== "none";
  const finished = playBrowser(text, style, gender, onStart);
  if (!audible) return finished.then(() => false);
  return finished.then(() => true);
}

export function stopSpeaking() {
  stopped = true;
  synth?.cancel();
  playing?.stop();
  playing = null;
}

// --- Microphone -----------------------------------------------------------------

let browserEarsOnly = false; // The player prefers the browser's own speech recognition
export const hasBrowserEars = Boolean(Recognition);
export function setBrowserEars(on) {
  browserEarsOnly = on && hasBrowserEars;
}

const canRecord = () => cloud.stt && !browserEarsOnly && Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
export const canListen = () => canRecord() || Boolean(Recognition);

let deviceId = "";
export function chooseMic(id) {
  deviceId = id;
}

const VIRTUAL = /iprojection|virtual|cable|stereo mix|voicemeeter/i;

// The physical microphone behind the system default. Windows may otherwise hand over its "communications" copy,
// and projector or meeting software adds microphones that carry no sound.
async function realMic() {
  if (deviceId && !["default", "communications"].includes(deviceId)) return deviceId;
  const mics = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
  const usual = mics.find((d) => d.deviceId === "default");
  const real = mics.filter((d) => d.deviceId && !["default", "communications"].includes(d.deviceId) && !VIRTUAL.test(d.label));
  return (real.find((d) => d.groupId === usual?.groupId) || real[0])?.deviceId || "";
}

export async function openMic() {
  // Laptops already clean their microphones. A second round of noise removal cuts the ends off words.
  const audio = { echoCancellation: true, noiseSuppression: false, autoGainControl: true };
  const id = await realMic();
  if (id) {
    try {
      return await navigator.mediaDevices.getUserMedia({ audio: { ...audio, deviceId: { exact: id } } });
    } catch (error) {
      if (error.name === "NotAllowedError") throw error; // Anything else means it was unplugged since
    }
  }
  return navigator.mediaDevices.getUserMedia({ audio });
}

export async function listMics() {
  const devices = await navigator.mediaDevices.enumerateDevices();
  return devices.filter((d) => d.kind === "audioinput" && !["default", "communications"].includes(d.deviceId) && !VIRTUAL.test(d.label));
}

export const currentMic = realMic;

function attachMeter(stream) {
  const source = context().createMediaStreamSource(stream);
  const meter = context().createAnalyser();
  meter.fftSize = 2048;
  source.connect(meter);
  const samples = new Float32Array(meter.fftSize);
  return {
    read() {
      meter.getFloatTimeDomainData(samples);
      return Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
    },
    close: () => source.disconnect(),
  };
}

// Live level for the microphone check. Returns a function that stops it.
export async function watchMic(onLevel) {
  await context().resume();
  const stream = await openMic();
  const meter = attachMeter(stream);
  const timer = setInterval(() => onLevel(meter.read()), 60);
  return () => {
    clearInterval(timer);
    meter.close();
    stream.getTracks().forEach((track) => track.stop());
  };
}

// Below this, the microphone is muted or the wrong one is selected.
export const DEAD_LEVEL = 0.0008;

// Asks for permission before the call, so the browser prompt never interrupts it.
export async function askForMic() {
  if (!navigator.mediaDevices?.getUserMedia) return false;
  try {
    (await openMic()).getTracks().forEach((track) => track.stop());
    return true;
  } catch {
    return false;
  }
}

// Speech models invent words on long silence, so the clip starts just before the player does.
// It becomes 16 kHz WAV, which every listener accepts.
async function speechOnly(blob, from) {
  const sound = await context().decodeAudioData(await blob.arrayBuffer());
  const start = Math.min(Math.max(0, from), Math.max(0, sound.duration - 0.3));
  const rate = 16000;
  const offline = new OfflineAudioContext(1, Math.ceil((sound.duration - start) * rate), rate);
  const source = offline.createBufferSource();
  source.buffer = sound;
  source.connect(offline.destination);
  source.start(0, start);
  const samples = (await offline.startRendering()).getChannelData(0);
  const file = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const word = (at, text) => [...text].forEach((c, i) => file.setUint8(at + i, c.charCodeAt(0)));
  word(0, "RIFF"); file.setUint32(4, 36 + samples.length * 2, true); word(8, "WAVEfmt ");
  file.setUint32(16, 16, true); file.setUint16(20, 1, true); file.setUint16(22, 1, true);
  file.setUint32(24, rate, true); file.setUint32(28, rate * 2, true); file.setUint16(32, 2, true); file.setUint16(34, 16, true);
  word(36, "data"); file.setUint32(40, samples.length * 2, true);
  samples.forEach((v, i) => file.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true));
  return new Blob([file], { type: "audio/wav" });
}

export class Listener {
  constructor(handlers, hearUrl) {
    this.handlers = handlers;
    this.hearUrl = hearUrl;
    this.cloud = canRecord() && Date.now() >= earsRestUntil;
    this.session = null;
  }

  get engine() {
    return this.cloud ? "whisper" : "browser";
  }

  // The browser's own speech recognition takes over when ours is out. False when there is none.
  switchToBrowser(seconds) {
    if (!this.cloud || !Recognition) return false;
    earsRestUntil = Date.now() + (seconds || 120) * 1000;
    this.close();
    this.cloud = false;
    return true;
  }

  // Opening a microphone takes a moment. Doing it while the phone is answered keeps the first word.
  async warm() {
    if (!this.cloud) return;
    this.stream ??= await openMic().catch(() => undefined);
  }

  start() {
    if (this.session) return;
    if (this.cloud) this.record();
    else if (Recognition) this.recognize();
    else this.handlers.onDenied("unsupported");
  }

  // Records until the player stops talking, then sends the clip for transcription.
  async record() {
    const session = { stop: () => {} };
    this.session = session;
    try {
      this.stream ??= await openMic();
    } catch {
      if (this.session === session) this.session = null;
      return this.handlers.onDenied("mic");
    }
    if (this.session !== session) return;
    const meter = attachMeter(this.stream);
    const type = ["audio/webm;codecs=opus", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m));
    const recorder = new MediaRecorder(this.stream, { audioBitsPerSecond: 96000, ...(type ? { mimeType: type } : {}) });
    const parts = [];
    recorder.ondataavailable = (event) => parts.push(event.data);
    const started = performance.now();
    // The room level carries over between replies, so someone who answers at once is not mistaken for noise.
    const known = this.floor !== undefined;
    let floor = this.floor ?? 0;
    let polls = 0;
    let peak = 0;
    let loud = 0;
    let lastLoud = 0;
    let firstLoud = 0;
    let timer;

    const finish = (send) => {
      clearInterval(timer);
      meter.close();
      this.handlers.onLevel(0);
      recorder.onstop = send ? () => this.transcribe(session, new Blob(parts, { type: recorder.mimeType }), firstLoud ? (firstLoud - started) / 1000 - 0.5 : 0) : null;
      if (recorder.state !== "inactive") recorder.stop();
    };
    const report = (reason) => this.handlers.onMic({
      reason, peak: Number(peak.toFixed(4)), floor: Number(floor.toFixed(4)), device: this.stream.getAudioTracks()[0]?.label || "",
    });
    session.stop = () => finish(false);
    timer = setInterval(() => {
      const level = meter.read();
      const now = performance.now();
      polls += 1;
      peak = Math.max(peak, level);
      if (!known && polls <= 5) floor = polls === 1 ? Math.min(0.01, level) : Math.min(floor, level);
      const speaking = (known || polls > 5) && level > Math.max(0.0035, floor * 1.8);
      if (speaking) {
        loud += 1;
        firstLoud ||= now;
        lastLoud = now;
      } else {
        floor = level < floor ? floor * 0.7 + level * 0.3 : floor * 0.96 + level * 0.04;
      }
      this.handlers.onLevel(Math.min(1, level * 25));
      this.floor = floor;
      // Two readings are enough for a short "yes" or "no".
      const heard = loud >= 2;
      if (heard && (now - lastLoud > 650 || now - started > 15000)) finish(true);
      else if (!heard && now - started > (peak > 0.002 ? 6500 : 9000)) {
        if (peak > 0.002) {
          // Too quiet to be sure. Let the transcriber decide instead of ignoring the player.
          report("faint");
          return finish(true);
        }
        report(peak < DEAD_LEVEL ? "dead" : "silent");
        finish(false);
        this.session = null;
        this.handlers.onSilence();
      }
    }, 50);
    recorder.start();
  }

  async transcribe(session, recording, from) {
    this.handlers.onThinking();
    const blob = await speechOnly(recording, from).catch(() => recording);
    let text = "";
    let confidence = null;
    try {
      const response = await fetch(this.hearUrl, { method: "POST", headers: { "Content-Type": blob.type }, body: blob, signal: AbortSignal.timeout(20000) });
      if (!response.ok) throw await faultFrom(response, "ears");
      ({ text, confidence } = await response.json());
    } catch (error) {
      if (this.session !== session) return;
      this.session = null;
      if (error instanceof Fault) return this.handlers.onFault(error.message, error.after);
      return this.handlers.onFault(error.name === "TimeoutError" ? "ears:slow" : "line:offline");
    }
    if (this.session !== session) return;
    this.session = null;
    if (text) this.handlers.onFinal(text, confidence);
    else this.handlers.onSilence();
  }

  recognize() {
    const session = new Recognition();
    Object.assign(session, { lang: "ar-SA", interimResults: true, continuous: false });
    let finalText = "";
    let interim = "";
    let failed = false;
    let confidence = null;
    session.onresult = (event) => {
      interim = "";
      for (const result of event.results) {
        if (result.isFinal) {
          finalText = result[0].transcript.trim();
          confidence = result[0].confidence || null;
        } else interim += result[0].transcript;
      }
      this.handlers.onInterim(`${finalText} ${interim}`.trim());
      if (event.results[event.results.length - 1].isFinal) session.stop();
    };
    session.onspeechstart = () => this.handlers.onLevel(0.7);
    session.onspeechend = () => this.handlers.onLevel(0);
    session.onerror = (event) => {
      if (["not-allowed", "service-not-allowed", "audio-capture", "network"].includes(event.error)) {
        failed = true;
        this.handlers.onDenied(event.error === "network" ? "service" : "mic");
      }
    };
    session.onend = () => {
      if (this.session !== session) return;
      this.session = null;
      if (failed) return;
      const text = finalText || interim.trim();
      if (text) this.handlers.onFinal(text, confidence);
      else this.handlers.onSilence();
    };
    this.session = session;
    try {
      session.start();
    } catch {
      this.session = null;
      this.handlers.onDenied("mic");
    }
  }

  // The microphone track itself goes silent, not only our recording of it.
  mute(on) {
    this.stream?.getAudioTracks().forEach((track) => { track.enabled = !on; });
  }

  stop() {
    const session = this.session;
    this.session = null;
    (session?.abort || session?.stop)?.call(session);
  }

  close() {
    this.stop();
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
  }
}

// --- Tones ----------------------------------------------------------------------

// Marimba ringtone: [beat, semitones above A4].
const MELODY = [[0, 3], [1, 7], [2, 10], [3, 15], [5, 12], [6, 10], [8, 7], [9, 10], [10, 12], [12, 10], [13, 7], [14, 3]];
const BEAT = 0.145;

function marimba(frequency, at, level) {
  // Wooden bar: a round fundamental and a short bright overtone.
  [[1, level, 0.55], [3.93, level * 0.28, 0.12]].forEach(([ratio, peak, length]) => {
    const tone = context().createOscillator();
    const gain = context().createGain();
    tone.frequency.value = frequency * ratio;
    gain.gain.setValueAtTime(0.0001, at);
    gain.gain.exponentialRampToValueAtTime(peak, at + 0.006);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + length);
    tone.connect(gain).connect(context().destination);
    tone.start(at);
    tone.stop(at + length);
  });
}

export class Ringtone {
  // Called from a tap, because browsers block audio until then.
  prime() {
    context().resume();
  }

  start() {
    context().resume();
    const phrase = () => {
      const from = context().currentTime + 0.05;
      MELODY.forEach(([beat, step]) => {
        const frequency = 440 * 2 ** (step / 12);
        marimba(frequency, from + beat * BEAT, 0.2);
        if (beat % 4 === 0) marimba(frequency / 2, from + beat * BEAT, 0.12);
      });
      navigator.vibrate?.([400, 200, 400]);
    };
    phrase();
    this.timer = setInterval(phrase, 16 * BEAT * 1000 + 350);
  }

  // Dual tones of a real keypad.
  key(symbol) {
    const position = "123456789*0#".indexOf(symbol);
    if (position < 0) return;
    const at = context().currentTime;
    const gain = context().createGain();
    gain.gain.value = 0.07;
    gain.connect(context().destination);
    [[697, 770, 852, 941][Math.floor(position / 3)], [1209, 1336, 1477][position % 3]].forEach((frequency) => {
      const tone = context().createOscillator();
      tone.frequency.value = frequency;
      tone.connect(gain);
      tone.start(at);
      tone.stop(at + 0.14);
    });
  }

  // Soft two-note chime for notifications.
  chime() {
    [[880, 0], [1318, 0.11]].forEach(([frequency, offset]) => {
      const at = context().currentTime + offset;
      const gain = context().createGain();
      const tone = context().createOscillator();
      gain.gain.setValueAtTime(0.09, at);
      gain.gain.exponentialRampToValueAtTime(0.001, at + 0.35);
      tone.frequency.value = frequency;
      tone.connect(gain).connect(context().destination);
      tone.start(at);
      tone.stop(at + 0.36);
    });
  }

  // Falling tone of a phone running out of battery.
  powerDown() {
    const at = context().currentTime;
    const gain = context().createGain();
    const tone = context().createOscillator();
    tone.frequency.setValueAtTime(620, at);
    tone.frequency.exponentialRampToValueAtTime(150, at + 0.5);
    gain.gain.setValueAtTime(0.1, at);
    gain.gain.exponentialRampToValueAtTime(0.001, at + 0.55);
    tone.connect(gain).connect(context().destination);
    tone.start(at);
    tone.stop(at + 0.56);
  }

  // Three short beeps, the sound of a closed line.
  hangup() {
    [0, 0.5, 1].forEach((offset) => {
      const at = context().currentTime + offset;
      const gain = context().createGain();
      const tone = context().createOscillator();
      gain.gain.value = 0.1;
      tone.frequency.value = 425;
      tone.connect(gain).connect(context().destination);
      tone.start(at);
      tone.stop(at + 0.25);
    });
  }

  stop() {
    clearInterval(this.timer);
    navigator.vibrate?.(0);
  }
}
