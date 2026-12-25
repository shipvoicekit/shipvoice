// The browser objects RealtimeKit's SDK reads that Node does not have. The SDK itself runs
// unchanged; what is missing here (audio levels, page visibility) it treats as "unknown".

class Target extends EventTarget {
  addListener(type, fn) {
    this.addEventListener(type, fn);
  }
  removeListener(type, fn) {
    this.removeEventListener(type, fn);
  }
}

function element() {
  return Object.assign(new Target(), {
    style: {},
    children: [],
    setAttribute() {},
    getAttribute: () => null,
    appendChild: (child) => child,
    removeChild: (child) => child,
    remove() {},
    play: async () => {},
    pause() {},
    getContext: () => null,
    canPlayType: () => "",
  });
}

// The worker-timers package keeps its timers in a Worker, so a hidden tab can't slow them.
// Node has no tabs: the same messages, answered in this process.
class TimerWorker extends Target {
  timers = new Map();

  postMessage({ id, method, params: { timerId, timerType, delay } }) {
    const key = `${timerType}:${timerId}`;
    clearTimeout(this.timers.get(key));
    this.timers.delete(key);
    if (method === "set") {
      const fire = () => {
        this.timers.delete(key);
        this.reply({ id: null, method: "call", params: { timerId, timerType } });
      };
      this.timers.set(key, setTimeout(fire, delay));
    } else {
      setImmediate(() => this.reply({ id, error: null }));
    }
  }

  reply(data) {
    this.dispatchEvent(new MessageEvent("message", { data }));
  }

  terminate() {
    for (const timer of this.timers.values()) clearTimeout(timer);
  }
}

// The SDK measures how loud its own microphone is, and can't join without somewhere to ask.
// Here the answer is always silence.
class SilentAudioContext extends Target {
  state = "running";
  createAnalyser() {
    return {
      fftSize: 2048,
      get frequencyBinCount() {
        return this.fftSize / 2;
      },
      getFloatTimeDomainData: (samples) => samples.fill(0),
      getByteTimeDomainData: (samples) => samples.fill(128),
      connect() {},
      disconnect() {},
    };
  }
  createMediaStreamSource() {
    return { connect() {}, disconnect() {} };
  }
  async resume() {}
  async close() {
    this.state = "closed";
  }
}

export function installBrowserGlobals(wrtc) {
  const define = (name, value) =>
    Object.defineProperty(globalThis, name, { value, writable: true, configurable: true });

  for (const [name, value] of Object.entries(wrtc)) {
    if (/^(RTC|MediaStream)/.test(name)) define(name, value);
  }
  // wrtc has no statistics for one track; the SDK asks every few seconds and each one fails
  const getStats = { value: async () => new Map(), configurable: true };
  const withStats = (transceiver) => {
    Object.defineProperty(transceiver.sender, "getStats", getStats);
    Object.defineProperty(transceiver.receiver, "getStats", getStats);
    return transceiver;
  };
  class RTCPeerConnection extends wrtc.RTCPeerConnection {
    constructor(...args) {
      super(...args);
      // first in line, so the SDK never sees a person's track without it
      this.addEventListener("track", ({ transceiver }) => withStats(transceiver));
    }
    addTransceiver(...args) {
      return withStats(super.addTransceiver(...args));
    }
    getTransceivers() {
      return super.getTransceivers().map(withStats);
    }
  }
  define("RTCPeerConnection", RTCPeerConnection);
  const page = new Target();
  for (const name of ["addEventListener", "removeEventListener", "dispatchEvent"]) {
    if (!(name in globalThis)) define(name, page[name].bind(page));
  }
  define("window", globalThis);
  define("self", globalThis);
  const location = new URL("http://localhost/");
  define("location", location);
  define(
    "document",
    Object.assign(new Target(), {
      createElement: element,
      body: element(),
      head: element(),
      documentElement: element(),
      visibilityState: "visible",
      hidden: false,
      hasFocus: () => true,
      querySelector: () => null,
      querySelectorAll: () => [],
      getElementById: () => null,
      location,
    }),
  );
  define("navigator", {
    // the SDK picks its WebRTC path from the browser's name; wrtc is Chrome's WebRTC
    userAgent:
      "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
    platform: "Linux x86_64",
    language: "en-US",
    languages: ["en-US"],
    onLine: true,
    hardwareConcurrency: 4,
    mediaDevices: Object.assign(new Target(), {
      enumerateDevices: async () => [],
      getUserMedia: async () => {
        throw new DOMException("no microphone here", "NotFoundError");
      },
      getSupportedConstraints: () => ({}),
    }),
    permissions: { query: async () => Object.assign(new Target(), { state: "granted" }) },
  });
  define("Worker", TimerWorker);
  define("AudioContext", SilentAudioContext);
  if (!("HTMLElement" in globalThis)) define("HTMLElement", class HTMLElement {});
  if (!("HTMLVideoElement" in globalThis)) define("HTMLVideoElement", class HTMLVideoElement {});
  if (!("requestAnimationFrame" in globalThis)) {
    define("requestAnimationFrame", (fn) => setTimeout(() => fn(performance.now()), 16));
    define("cancelAnimationFrame", clearTimeout);
  }
  for (const name of ["localStorage", "sessionStorage"]) {
    const items = new Map();
    define(name, {
      getItem: (k) => (items.has(k) ? items.get(k) : null),
      setItem: (k, v) => void items.set(k, String(v)),
      removeItem: (k) => void items.delete(k),
      clear: () => items.clear(),
    });
  }
}
