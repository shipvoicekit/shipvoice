# @shipvoice/integration-instantly

Instantly's page: the Tools tab (what an agent can do with the workspace) and the Mailboxes tab (each sending mailbox, warm-up and today's sends).

It works without ShipVoice. Serve the Python package with 'shipvoice.sdk.plugins.serve', set SHIPVOICE_INSTANTLY_API_KEY, and draw the tab with 'standaloneHost' from '@shipvoice/sdk-ui'.

In ShipVoice Pro the same page also shows who each mailbox sends as, through host actions. The API key itself is Pro's to keep: the page connects, tests, reads and disconnects through the 'instantly' action the package declares ('InstantlyActions'), and Pro lists the tools.

MIT licensed.
