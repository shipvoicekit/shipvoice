// Stands in for @cloudflare/realtimekit in both engines. The one other person, John Doe,
// speaks with the agent's own voice: it comes back to the engine over a real WebRTC
// connection. Chat messages from the agent drive the rest, one word each.
(function (root, make) {
  if (typeof module === "object") module.exports = make();
  else root.RealtimeKitClient = make();
})(globalThis, function () {
  class Emitter {
    listeners = {};
    on(name, fn) {
      (this.listeners[name] ??= []).push(fn);
    }
    emit(name, ...args) {
      for (const fn of this.listeners[name] ?? []) fn(...args);
    }
  }

  async function loopback(track) {
    const [a, b] = [new RTCPeerConnection(), new RTCPeerConnection()];
    a.onicecandidate = ({ candidate }) => candidate && b.addIceCandidate(candidate);
    b.onicecandidate = ({ candidate }) => candidate && a.addIceCandidate(candidate);
    const heard = new Promise((resolve, reject) =>
      b.addEventListener("track", (e) => {
        // the SDK may ask before the answer is even made
        e.receiver.getStats().then(() => resolve(e.track), reject);
      }),
    );
    const { sender } = a.addTransceiver(track, { direction: "sendonly" }); // as the SDK does
    await sender.getStats();
    await a.setLocalDescription(await a.createOffer());
    await b.setRemoteDescription(a.localDescription);
    await b.setLocalDescription(await b.createAnswer());
    await a.setRemoteDescription(b.localDescription);
    for (const { receiver } of b.getTransceivers()) await receiver.getStats();
    return heard;
  }

  async function init({ authToken }) {
    if (authToken === "bad") throw new Error("Invalid auth token");
    // the SDK's microphone level, which it sets up only once the token is accepted
    const level = new AudioContext().createAnalyser();
    level.getFloatTimeDomainData(new Float32Array(level.frequencyBinCount));
    const john = { id: "john-1", name: "John Doe", audioEnabled: false, audioTrack: null };
    const people = new Map();
    const joined = Object.assign(new Emitter(), { toArray: () => [...people.values()] });
    const chat = new Emitter();
    const self = Object.assign(new Emitter(), {
      id: "agent-1",
      userId: "agent",
      customParticipantId: "shipvoice-agent",
      name: "George",
      audioEnabled: false,
      async enableAudio(track) {
        self.audioEnabled = true;
        const back = await loopback(track);
        Object.assign(john, { audioEnabled: true, audioTrack: back });
        joined.emit("audioUpdate", john);
      },
    });
    const say = (userId, message) =>
      chat.emit("chatUpdate", {
        action: "add",
        message: { type: "text", userId, displayName: john.name, message },
      });
    chat.sendTextMessage = async (text) => {
      say(self.userId, text); // the SDK echoes your own messages too
      if (text === "hello") say("john", "hi George");
      else if (text === "mute") joined.emit("audioUpdate", Object.assign(john, { audioEnabled: false }));
      else if (text === "reconnect") {
        self.emit("roomLeft", { state: "disconnected" });
        people.set("agent-0", { id: "agent-0", name: "George", customParticipantId: "shipvoice-agent" });
        people.set("kai-2", { id: "kai-2", name: "Kai Two", audioEnabled: false });
        self.emit("roomJoined", { reconnected: true });
      } else if (text === "host-mutes") {
        // what the SDK does with a custom track: it says off, and the track keeps sending
        self.audioEnabled = false;
        self.emit("audioUpdate", { audioEnabled: false });
      } else if (text === "host-allows") {
        self.audioEnabled = true;
        self.emit("audioUpdate", { audioEnabled: true });
      } else if (text === "kick") self.emit("roomLeft", { state: "kicked" });
      else if (text === "end") self.emit("roomLeft", { state: "ended" });
      else if (text === "fail") throw new Error("chat is off");
    };
    return {
      self,
      chat,
      participants: { joined },
      async join() {
        people.set(john.id, john);
        self.emit("roomJoined", {});
      },
      async leave() {
        self.emit("roomLeft", { state: "left" });
      },
    };
  }
  return { init };
});
