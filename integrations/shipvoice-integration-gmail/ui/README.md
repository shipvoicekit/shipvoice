# @shipvoice/integration-gmail

Gmail's page in the ShipVoice Pro console, with two tabs: Tools (what an agent can do through a mailbox its owner lets agents use) and Mailboxes. Each person on the team connects their own Gmail; the Mailboxes tab lists them, lets the owner keep their mail private or let agents use the mailbox, and disconnects one. A mailbox switched to read only is still read, and nothing sends from it: not a person, an agent or a campaign.

The mailboxes, their mail and the Google app people sign in through belong to ShipVoice Pro. This page only shows them, through the host's 'teamMailboxes' action and its sign-in step ('@shipvoice/sdk-ui' 0.1.3 or later). Outside Pro the Mailboxes tab says where mailboxes live.

MIT licensed.
