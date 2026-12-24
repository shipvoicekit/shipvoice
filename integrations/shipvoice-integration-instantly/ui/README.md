# @shipvoice/integration-instantly

Instantly's page: the Tools tab (what an agent can do with the workspace), the Mailboxes tab (each sending mailbox, warm-up and today's sends) and the Campaigns tab (every campaign; making one, writing its steps, picking its mailboxes, adding people, and starting or pausing it).

It works without ShipVoice. Serve the Python package with 'shipvoice.sdk.plugins.serve', set SHIPVOICE_INSTANTLY_API_KEY, and draw the tabs with 'standaloneHost' from '@shipvoice/sdk-ui'. People are then added by email.

In ShipVoice Pro the same page also uses what Pro keeps, through host actions: who each mailbox sends as, contacts, email templates, prospect lists and each person's own link. The API key itself is Pro's to keep: the page connects, tests, reads and disconnects through the 'instantly' action the package declares ('InstantlyActions'), and Pro lists the tools.

The sequence canvas is React Flow. Load '@xyflow/react/dist/style.css' once in your app; this package imports no CSS.

MIT licensed.
