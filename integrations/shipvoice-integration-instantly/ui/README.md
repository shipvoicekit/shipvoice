# @shipvoice/integration-instantly

Instantly's page in the ShipVoice Pro console: the Mailboxes tab (each sending mailbox, who it sends as, warm-up and today's sends) and the Campaigns tab (every campaign; making one, writing its steps, picking its mailboxes, adding people, and starting or pausing it).

The connection, the contacts, the email templates and the prospect lists belong to ShipVoice Pro. This page only shows and changes them, through Pro's own routes ('useConsoleApi' from '@shipvoice/sdk-ui' 0.1.2 or later). Pro draws the header, the API key dialog, Sync now and the Tools tab.

The sequence canvas is React Flow. The console loads '@xyflow/react/dist/style.css' once for every page, so this package imports no CSS and loads in Node.

MIT licensed.
