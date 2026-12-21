# shipvoice-integration-twilio

Twilio for ShipVoice Pro: the carrier behind a client's numbers, on the client's own Twilio account. It lists, searches, quotes and buys numbers, reads how each number's calls are trusted (Trust Hub and Messaging, never written), and reads how outbound calls were signed. On the same account it also does Lookup, WhatsApp templates, a message's status, a SIP trunk's recording and its recordings, and Verify.

It signs in with an API key (a Standard key does everything here) or the Auth token. ShipVoice keeps the sealed values, the LiveKit trunk the numbers ride on, and which agent answers each number.

MIT.
