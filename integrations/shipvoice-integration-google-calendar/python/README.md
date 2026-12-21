# shipvoice-integration-google-calendar

Google Calendar for ShipVoice Pro. Each person on a client's team connects their own calendar; agents book on the calendar of the person the caller asks for, and the console shows and changes each person's events.

The package reads and writes the Calendar API v3 over httpx. ShipVoice signs each person in with Google and passes the access token in; the package never sees the sign-in.

MIT.
