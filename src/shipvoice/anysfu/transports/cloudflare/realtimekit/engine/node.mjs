// The Node engine: the SDK in this process, with WebRTC from @roamhq/wrtc. No browser.
//   node node.mjs <folder with node_modules>
import { createRequire } from "node:module";
import path from "node:path";
import { installBrowserGlobals } from "./shim.mjs";
import { RATE, readFrames, sendAudio, sendEvent } from "./wire.mjs";
import { createMeeting } from "./meeting.mjs";

const require = createRequire(path.join(path.resolve(process.argv[2]), "index.cjs"));
const wrtc = require("@roamhq/wrtc");
installBrowserGlobals(wrtc);
const sdk = require("@cloudflare/realtimekit");
const RealtimeKit = sdk.default ?? sdk;

const FRAME = RATE / 100; // WebRTC takes and gives 10 ms at a time
const SILENCE = new Int16Array(FRAME);
const STALL_MS = 500; // behind by more than this, start again from now

class Voice {
  constructor() {
    this.source = new wrtc.nonstandard.RTCAudioSource();
    this.track = this.source.createTrack();
    this.queue = Buffer.alloc(0);
    this.silent = false;
    this.played = 0;
    this.reported = 0;
    this.next = performance.now();
    this.timer = setInterval(() => this.tick(), 5);
  }

  push(pcm) {
    this.queue = Buffer.concat([this.queue, pcm]);
  }

  // what is dropped counts as played, so Python's "sent minus played" is what is queued
  clear() {
    this.played += this.queue.length / 2;
    this.queue = Buffer.alloc(0);
  }

  // timers run late on a busy machine, so each tick sends every frame that is due
  tick() {
    const now = performance.now();
    if (now - this.next > STALL_MS) this.next = now;
    for (; this.next <= now; this.next += 10) this.frame();
    if (this.played - this.reported >= RATE / 25 || (this.played > this.reported && !this.queue.length)) {
      this.reported = this.played;
      sendEvent({ type: "played", samples: this.played });
    }
  }

  frame() {
    let samples = SILENCE;
    if (this.queue.length) {
      const n = Math.min(this.queue.length, FRAME * 2);
      samples = new Int16Array(FRAME);
      if (!this.silent) Buffer.from(samples.buffer).set(this.queue.subarray(0, n));
      this.queue = this.queue.subarray(n);
      this.played += n / 2;
    }
    this.source.onData({ samples, sampleRate: RATE, bitsPerSample: 16, channelCount: 1, numberOfFrames: FRAME });
  }
}

const voice = new Voice();

function capture(id, track) {
  const sink = new wrtc.nonstandard.RTCAudioSink(track);
  sink.ondata = ({ samples, sampleRate, channelCount }) => {
    const mono = toMono48k(samples, sampleRate, channelCount);
    sendAudio(id, Buffer.from(mono.buffer, mono.byteOffset, mono.byteLength));
  };
  return () => sink.stop();
}

// WebRTC picks the rate per frame; the contract is always 48 kHz mono
function toMono48k(samples, rate, channels) {
  if (rate === RATE && channels === 1) return samples;
  const frames = samples.length / channels;
  const out = new Int16Array(Math.round((frames * RATE) / rate));
  for (let i = 0; i < out.length; i++) {
    const at = (i * rate) / RATE;
    const a = Math.min(Math.floor(at), frames - 1);
    const b = Math.min(a + 1, frames - 1);
    let sum = 0;
    for (let c = 0; c < channels; c++) {
      const x = samples[a * channels + c];
      sum += x + (samples[b * channels + c] - x) * (at - a);
    }
    out[i] = Math.round(sum / channels);
  }
  return out;
}

const quit = () => process.exit(0);

const meeting = createMeeting({
  init: (options) => RealtimeKit.init(options),
  media: { track: voice.track, silence: (on) => (voice.silent = on), capture },
  emit(event) {
    sendEvent(event);
    if (event.type === "left") setTimeout(quit, 100);
  },
});

// the SDK's own background work must not take the call down with it
process.on("unhandledRejection", (e) => console.error("unhandled:", e?.message || e));
process.on("SIGTERM", () => meeting.command({ type: "leave" }));

readFrames({
  onCommand: (c) => (c.type === "clear" ? voice.clear() : meeting.command(c)),
  onAudio: (pcm) => voice.push(pcm),
  onEnd: () => {
    // Python is gone: leave, so no silent agent stays in the meeting
    setTimeout(quit, 2000);
    meeting.command({ type: "leave" });
  },
});
sendEvent({ type: "ready" });
