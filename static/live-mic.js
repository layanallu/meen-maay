// Runs on the audio thread: 40 ms pieces of the microphone as 16-bit samples at 24 kHz, with how loud each one is.
const RATE = 24000;

class Mic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Int16Array(960);
    this.filled = 0;
    this.energy = 0;
    // Phones record at their own rate, so every output sample is the average of the input it covers.
    this.step = sampleRate / RATE;
    this.sum = 0;
    this.covered = 0;
  }

  push(value) {
    const sample = Math.max(-1, Math.min(1, value));
    this.energy += sample * sample;
    this.samples[this.filled++] = sample * 32767;
    if (this.filled < this.samples.length) return;
    const piece = this.samples.slice();
    this.port.postMessage({ audio: piece.buffer, level: Math.sqrt(this.energy / piece.length) }, [piece.buffer]);
    this.filled = 0;
    this.energy = 0;
  }

  process([[channel]], [[out]]) {
    const length = channel?.length || out?.length || 128;
    for (let i = 0; i < length; i += 1) {
      let left = 1; // How much of this input sample is still unused
      const value = channel ? channel[i] : 0;
      while (left > 1e-9) {
        const part = Math.min(left, this.step - this.covered);
        this.sum += value * part;
        this.covered += part;
        left -= part;
        if (this.covered >= this.step - 1e-9) {
          this.push(this.sum / this.step);
          this.sum = 0;
          this.covered = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("mic", Mic);
