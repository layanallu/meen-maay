// Runs on the audio thread: 40 ms pieces of the microphone as 16-bit samples, with how loud each one is.
class Mic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Int16Array(960);
    this.filled = 0;
    this.energy = 0;
  }

  process([[channel]]) {
    for (const value of channel || []) {
      const sample = Math.max(-1, Math.min(1, value));
      this.energy += sample * sample;
      this.samples[this.filled++] = sample * 32767;
      if (this.filled === this.samples.length) {
        const piece = this.samples.slice();
        this.port.postMessage({ audio: piece.buffer, level: Math.sqrt(this.energy / piece.length) }, [piece.buffer]);
        this.filled = 0;
        this.energy = 0;
      }
    }
    return true;
  }
}
registerProcessor("mic", Mic);
