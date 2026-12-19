# shipvoice-plugins-providers

Every speech-to-text, LLM, text-to-speech and realtime provider a ShipVoice agent can use, in one package.

Each provider runs on LiveKit's own plugin for that vendor (`livekit-plugins-<vendor>`). This package adds what ShipVoice needs to list and check it: the provider's id, what it does, the keys it needs, and how an agent's voice settings map onto LiveKit's.

## Install

One extra per provider installs LiveKit's plugin for it:

```sh
pip install "shipvoice-plugins-providers[deepgram,openai,cartesia]"
pip install "shipvoice-plugins-providers[all]"
```

Then name the provider in an agent's config by its id, for example `deepgram`.

## Providers

The full table, with what each one does, is in the [repository README](../../../README.md#providers).

## License

MIT
