# shipvoice-integration-photon

Photon for ShipVoice Pro. A client's agents answer iMessage, SMS, WhatsApp, Telegram and email from the client's own Photon project, and message the caller during a call.

This package reaches Photon through Photon's own Python SDK (photonhq-api, Apache-2.0): users and conversations, sending and reading messages, typing, the webhook subscription and the check of each signed event. ShipVoice keeps the conversations, who may be messaged, and the agent that answers.

The client pastes the project ID (pho_prj_...) and a project API key (pho_sk_...) with project:read, project:write and platforms:read.

MIT.
