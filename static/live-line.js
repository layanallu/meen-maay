// An open line to a live caller. Both directions stay open the whole time, so either side can cut in.

const RATE = 24000;
const PIECE = 0.04; // Seconds in each microphone piece
const LEAD = 0.15; // Seconds of the caller kept ready, so a late piece leaves no gap
const MOST_LEAD = 0.45;
const SPEECH = 0.35; // A cough or a door is shorter than this, a sentence is longer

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

export class LiveLine {
  // handlers: onReady, onWords(who, text), onInbox, onLevel(level), onEnd(message), onMic(allowed), onCut, onGap(ms), onOther(message)
  constructor(handlers) {
    this.handlers = handlers;
    this.queue = new Set();
    this.next = 0;
    this.duck = ducker();
    this.lead = LEAD;
    this.arrived = 0;
    this.ready = false;
    this.muted = false;
    this.closed = false;
    this.volume = 1;
  }

  // Must run inside a tap. Without a microphone the line still opens, and the player writes.
  async open(url, microphone = null) {
    // The phone's own rate, since not every browser can bring a microphone into another one
    this.audio = new (window.AudioContext || window.webkitAudioContext)();
    this.audio.resume();
    this.gain = this.audio.createGain();
    this.gain.gain.value = this.volume;
    this.gain.connect(this.audio.destination);
    const [stream] = await Promise.all([
      microphone ? microphone().catch(() => null) : null,
      this.audio.audioWorklet.addModule("live-mic.js"),
    ]);
    if (this.closed) return stream?.getTracks().forEach((track) => track.stop());
    this.stream = stream;
    if (microphone) this.handlers.onMic?.(Boolean(stream));
    // Runs with silence when there is no microphone: the server reads a page without sound as a closed page.
    this.mic = new AudioWorkletNode(this.audio, "mic", { numberOfInputs: 1, numberOfOutputs: 1 });
    this.mic.connect(this.audio.createGain()).connect(this.audio.destination);
    if (stream) this.audio.createMediaStreamSource(stream).connect(this.mic);
    this.mic.port.onmessage = ({ data }) => this.heard(data);
    this.mute(this.muted);
    this.socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${url}`);
    this.socket.binaryType = "arraybuffer";
    this.socket.onmessage = ({ data }) => this.receive(data);
    this.socket.onclose = ({ code }) => this.finish({ why: code === 4409 ? "busy" : "down" });
  }

  receive(data) {
    if (this.closed) return;
    if (data instanceof ArrayBuffer) return this.play(data);
    const message = JSON.parse(data);
    if (message.type === "ready") this.ready = true;
    if (message.type === "cut") this.clear();
    if (message.type === "words") return this.handlers.onWords(message.who, message.text);
    if (message.type === "inbox") return this.handlers.onInbox?.();
    if (message.type === "end") {
      // A goodbye that is still playing is heard to its end
      const left = message.why === "caller" ? Math.max(0, this.next - this.audio.currentTime) : 0;
      this.ending = true;
      setTimeout(() => this.finish(message), Math.min(4, left) * 1000);
      return;
    }
    if (message.type === "ready") return this.handlers.onReady?.(message);
    this.handlers.onOther?.(message);
  }

  play(data) {
    const samples = new Int16Array(data);
    const buffer = this.audio.createBuffer(1, samples.length, RATE);
    buffer.getChannelData(0).set(Float32Array.from(samples, (value) => value / 32768));
    const source = this.audio.createBufferSource();
    source.buffer = buffer;
    source.connect(this.gain);
    const now = this.audio.currentTime;
    if (this.next < now) {
      // Pieces that were still coming and ran dry are a gap the player hears. More is kept ready from then on.
      if (this.next && now - this.arrived < 1) {
        this.handlers.onGap?.(Math.round((now - this.next) * 1000));
        this.lead = Math.min(MOST_LEAD, this.lead + 0.1);
      }
      this.next = now + this.lead;
    }
    this.arrived = now;
    source.start(this.next);
    this.next += buffer.duration;
    this.queue.add(source);
    source.onended = () => this.queue.delete(source);
  }

  // Sound arrives faster than it is heard, so the caller may still be in the middle of his sentence
  speaking() {
    return this.next > this.audio.currentTime;
  }

  clear() {
    this.queue.forEach((source) => source.stop());
    this.queue.clear();
    this.next = 0;
  }

  heard({ audio, level }) {
    if (this.closed) return;
    this.handlers.onLevel?.(level);
    if (this.ready && !this.ending && this.socket?.readyState === WebSocket.OPEN) this.socket.send(audio);
    const now = this.audio.currentTime;
    const mode = this.duck(level, this.next > now);
    this.gain.gain.setTargetAtTime(this.volume * ({ full: 1, soft: 0.7, stop: 0.3 })[mode], now, 0.04);
    // The caller decides by himself when to stop. Anything he had already sent would still play over the player.
    if (mode === "stop" && this.next - now > 0.5) {
      this.clear();
      this.handlers.onCut?.();
    }
  }

  tell(text) {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(text);
  }

  say(text) {
    this.clear();
    this.tell(`say:${text}`);
  }

  // The player may change their mind about the microphone in the middle of the call. Throws when the browser refuses.
  async useMic(microphone) {
    if (!this.stream) {
      const stream = await microphone();
      if (this.closed) return stream.getTracks().forEach((track) => track.stop());
      this.stream = stream;
      this.audio.createMediaStreamSource(stream).connect(this.mic);
    }
    this.mute(false);
  }

  // Silence is sent while muted, as on a real phone.
  mute(on) {
    this.muted = on;
    this.stream?.getAudioTracks().forEach((track) => { track.enabled = !on; });
  }

  setVolume(level) {
    this.volume = level;
  }

  finish(message) {
    if (this.closed) return;
    this.close();
    this.handlers.onEnd(message);
  }

  // Closes without a word to the page. Used when the player hangs up.
  close() {
    if (this.closed) return;
    this.closed = true;
    this.tell("hangup");
    this.stream?.getTracks().forEach((track) => track.stop());
    this.mic?.port.close();
    this.audio?.close();
    setTimeout(() => this.socket?.close(), 300);
  }
}
