// One meeting through Cloudflare's RealtimeKit SDK, the same in both engines. It runs in
// Node (node.mjs) and in a Chrome page (page.mjs), so it touches neither's own APIs.
//
//   init   the SDK's RealtimeKitClient.init
//   media  { track, silence(on), capture(id, track) -> stop }: the agent's voice as a track,
//          that voice cut or back, and a person's track to the contract
//   emit   sends one event to Python

// states the SDK leaves for good; "disconnected" is not one, because it reconnects itself
const GONE = new Set(["left", "kicked", "ended", "rejected", "failed", "connected-meeting"]);

const ALIVE_MS = 1000; // a sign of life, so Python can tell a quiet meeting from a stuck engine

export function createMeeting({ init, media, emit }) {
  let meeting = null;
  let inside = false;
  let gone = false;
  let silenced = false; // muted by a host
  const people = new Map(); // id -> { track, stop }

  function leave(reason) {
    if (gone) return;
    gone = true;
    for (const person of people.values()) person.stop?.();
    people.clear();
    emit({ type: "left", reason });
  }

  function hear(p) {
    const person = people.get(p.id);
    if (!person) return;
    const track = (p.audioEnabled && p.audioTrack) || null;
    if (track === person.track) return;
    person.stop?.();
    person.track = track;
    person.stop = track ? media.capture(p.id, track) : null;
    if (!track) emit({ type: "muted", id: p.id });
  }

  // our own seat from before a crash can stay in the meeting for a while
  const isAgent = (p) =>
    Boolean(p.customParticipantId) && p.customParticipantId === meeting.self.customParticipantId;

  function arrived(p) {
    if (isAgent(p)) return;
    if (!people.has(p.id)) {
      people.set(p.id, { track: null, stop: null });
      emit({ type: "person_joined", id: p.id, name: p.name || "" });
    }
    hear(p);
  }

  function departed(id) {
    const person = people.get(id);
    if (!person) return;
    person.stop?.();
    people.delete(id);
    emit({ type: "person_left", id });
  }

  // after a join or a reconnect: the SDK's list is the truth
  function sync() {
    const joined = meeting.participants.joined.toArray();
    const ids = new Set(joined.map((p) => p.id));
    for (const id of [...people.keys()]) if (!ids.has(id)) departed(id);
    for (const p of joined) arrived(p);
  }

  async function speak() {
    if (!meeting.self.audioEnabled && !silenced) await meeting.self.enableAudio(media.track);
  }

  // A host's mute turns the SDK's microphone off, but a custom track like ours keeps
  // sending, so the voice itself has to stop
  function heard({ audioEnabled }) {
    if (!inside || silenced === !audioEnabled) return;
    silenced = !audioEnabled;
    media.silence(silenced);
    emit({ type: "silenced", on: silenced });
  }

  async function join(token) {
    meeting = await init({ authToken: token, defaults: { audio: false, video: false } });
    const { self, participants, chat } = meeting;
    participants.joined.on("participantJoined", arrived);
    participants.joined.on("participantLeft", (p) => departed(p.id));
    participants.joined.on("audioUpdate", hear);
    chat?.on("chatUpdate", ({ action, message }) => {
      if (action !== "add" || message.type !== "text" || message.userId === self.userId) return;
      emit({ type: "chat", id: message.userId, name: message.displayName || "", text: message.message });
    });
    self.on("audioUpdate", heard);
    self.on("waitlisted", () => emit({ type: "waiting" }));
    self.on("roomLeft", ({ state }) => {
      inside = false;
      if (GONE.has(state)) leave(state);
      else emit({ type: "disconnected" });
    });
    self.on("roomJoined", async () => {
      try {
        await speak();
        inside = true;
        emit({ type: "joined", id: self.id, name: self.name || "" });
        sync();
      } catch (e) {
        fail(e);
      }
    });
    await meeting.join();
  }

  function fail(e) {
    emit({ type: "error", message: String(e?.message || e) });
    leave("failed");
  }

  setInterval(() => emit({ type: "alive" }), ALIVE_MS);

  return {
    async command(c) {
      try {
        if (c.type === "join") await join(c.token);
        else if (c.type === "chat") await meeting?.chat.sendTextMessage(c.text);
        else if (c.type === "leave") {
          await meeting?.leave();
          leave("left");
        }
      } catch (e) {
        if (c.type === "chat") emit({ type: "log", message: `chat not sent: ${e?.message || e}` });
        else fail(e);
      }
    },
  };
}
