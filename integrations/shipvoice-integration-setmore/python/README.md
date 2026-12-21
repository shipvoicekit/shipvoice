# shipvoice-integration-setmore

Setmore for ShipVoice Pro. Agents book, move and cancel the caller's appointment with one staff member's free service, and send the paid consult's page; each staff member's calendar shows as a team member's own calendar.

The package reads and writes Setmore's v2 API over httpx. The client pastes the refresh token Setmore emails the account owner, and picks the staff member and the service; the test lists both with their keys.

Setmore has no webhooks, so bookings made on Setmore's own page are read by polling.

MIT.
