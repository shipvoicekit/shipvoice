// Audio thread of the Chrome engine's page. 48 kHz mono, s16le at the edges.

// the agent's voice: plays what it is given, silence when it has nothing
class Voice extends AudioWorkletProcessor {
  constructor() {
    super();
    this.queue = [];
    this.at = 0;
    this.played = 0;
    this.reported = 0;
    this.port.onmessage = ({ data }) => {
      if (data) this.queue.push(new Int16Array(data));
      else {
        // what is dropped counts as played, as in node.mjs
        this.played += this.queue.reduce((n, chunk) => n + chunk.length, -this.at);
        this.queue = [];
        this.at = 0;
      }
    };
  }

  process(_inputs, [[out]]) {
    for (let i = 0; i < out.length && this.queue.length; i++) {
      out[i] = this.queue[0][this.at++] / 32768;
      this.played++;
      if (this.at === this.queue[0].length) {
        this.queue.shift();
        this.at = 0;
      }
    }
    if (this.played - this.reported >= 1920 || (this.played > this.reported && !this.queue.length)) {
      this.reported = this.played;
      this.port.postMessage(this.played);
    }
    return true;
  }
}

// one person's audio, in 10 ms chunks
class Tap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chunk = new Int16Array(480);
    this.at = 0;
  }

  process([[input]]) {
    for (const x of input ?? []) {
      this.chunk[this.at++] = Math.max(-1, Math.min(1, x)) * 32767;
      if (this.at === 480) {
        this.port.postMessage(this.chunk.buffer.slice(0));
        this.at = 0;
      }
    }
    return true;
  }
}

registerProcessor("voice", Voice);
registerProcessor("tap", Tap);
