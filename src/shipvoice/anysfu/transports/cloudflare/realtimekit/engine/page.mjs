// Runs in the Chrome engine's page: audio in and out through one AudioContext.
import { createMeeting } from "/meeting.mjs";

const emit = (event) => window.toEngine(JSON.stringify(event));
const base64 = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer)));

const context = new AudioContext({ sampleRate: 48000, latencyHint: "interactive" });
await context.audioWorklet.addModule("/worklet.js");
await context.resume();

const voice = new AudioWorkletNode(context, "voice", { numberOfInputs: 0, outputChannelCount: [1] });
const out = new MediaStreamAudioDestinationNode(context, { channelCount: 1 });
const volume = new GainNode(context, { channelCount: 1 });
voice.connect(volume).connect(out);
voice.port.onmessage = ({ data }) => emit({ type: "played", samples: data });

function capture(id, track) {
  const stream = new MediaStream([track]);
  // Chrome only decodes a remote track that some element is playing
  const player = Object.assign(new Audio(), { srcObject: stream, muted: true });
  player.play().catch(() => {});
  const source = new MediaStreamAudioSourceNode(context, { mediaStream: stream });
  const tap = new AudioWorkletNode(context, "tap", { numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit" });
  tap.port.onmessage = ({ data }) => window.toEngineAudio(`${id} ${base64(data)}`);
  source.connect(tap);
  return () => {
    tap.port.onmessage = null;
    source.disconnect();
    player.srcObject = null;
  };
}

const meeting = createMeeting({
  init: (options) => window.RealtimeKitClient.init(options),
  media: {
    track: out.stream.getAudioTracks()[0],
    silence: (on) => (volume.gain.value = on ? 0 : 1),
    capture,
  },
  emit,
});

window.command = (c) => {
  if (c.type === "clear") voice.port.postMessage(null);
  else meeting.command(c);
};
window.play = (text) => {
  const bytes = Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  voice.port.postMessage(bytes.buffer, [bytes.buffer]);
};
emit({ type: "ready" });
