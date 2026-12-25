// The contract between Python and an engine, on stdin and stdout. See contract.py.
//
// Every frame is [type: 1 byte][length: 4 bytes, big endian][payload].
//   type 1  JSON: a command (to the engine) or an event (from it)
//   type 2  audio, 48 kHz mono s16le. To the engine: the agent's voice.
//           From it: [id length: 1 byte][person id][10 ms of that person]

import net from "node:net";

export const JSON_FRAME = 1;
export const AUDIO_FRAME = 2;
export const RATE = 48000;

// stdout belongs to the contract, so everything that logs goes to stderr
for (const level of ["log", "info", "debug", "warn"]) console[level] = console.error;

// not process.stdout: that one blocks this whole process while Python is not reading
const out = new net.Socket({ fd: 1, readable: false, writable: true });
const MAX_HELD = 100; // people's audio kept while Python is not reading: 1 s of one person
let held = [];

function send(type, payload) {
  const head = Buffer.alloc(5);
  head.writeUInt8(type, 0);
  head.writeUInt32BE(payload.length, 1);
  const frame = Buffer.concat([head, payload]);
  if (type === AUDIO_FRAME && out.writableNeedDrain) {
    held.push(frame);
    if (held.length > MAX_HELD) held.shift(); // the oldest: late audio is no use
  } else out.write(frame);
}
out.on("drain", () => {
  const frames = held;
  held = [];
  for (const frame of frames) out.write(frame);
});

export const sendEvent = (event) => send(JSON_FRAME, Buffer.from(JSON.stringify(event)));

export function sendAudio(id, pcm) {
  const name = Buffer.from(id);
  send(AUDIO_FRAME, Buffer.concat([Buffer.from([name.length]), name, pcm]));
}

// Calls onCommand(object) or onAudio(Buffer) per frame, and onEnd when Python is gone.
export function readFrames({ onCommand, onAudio, onEnd }) {
  let buf = Buffer.alloc(0);
  process.stdin.on("data", (chunk) => {
    buf = buf.length ? Buffer.concat([buf, chunk]) : chunk;
    while (buf.length >= 5) {
      const size = buf.readUInt32BE(1);
      if (buf.length < 5 + size) break;
      const type = buf[0];
      const payload = buf.subarray(5, 5 + size);
      buf = buf.subarray(5 + size);
      if (type === JSON_FRAME) onCommand(JSON.parse(payload.toString()));
      else if (type === AUDIO_FRAME) onAudio(payload);
    }
  });
  process.stdin.on("end", onEnd);
  process.stdin.on("error", onEnd);
  out.on("error", onEnd);
}
