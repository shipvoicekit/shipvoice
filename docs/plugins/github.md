# shipvoice-integration-github

GitHub for ShipVoice Pro. A client's repository posts its published releases to ShipVoice by webhook, and each one adds its title and notes to the client's Knowledge.

There is no GitHub App and no token: the person adds ShipVoice's webhook address and secret to the repository (Settings, Webhooks, the Releases event). The package checks each delivery's signature (X-Hub-Signature-256, an HMAC-SHA256 over the exact body) and reads what it says. ShipVoice keeps the address and secret and decides what a release starts.

MIT.
