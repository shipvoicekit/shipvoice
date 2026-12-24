# Notion: `shipvoice.knowledge.notion`

The pages you list in Notion, and the pages under them, copied into a vector database for `Knowledge`, read through Notion's own MCP server.

```bash
pip install "shipvoice[notion]"
```

```python
from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.notion import Notion
from shipvoice.vectordb.qdrant import Qdrant

knowledge = Knowledge(source=Notion(pages=["https://www.notion.so/..."]), db=Qdrant())
await knowledge.sync()
```

The token is an access token from Notion's sign-in to its MCP server, in `SHIPVOICE_NOTION_TOKEN` or `token=`. Only the listed pages are read, with their subpages two levels down and at most 200 pages in all (`depth=`, `limit=`). A database among them is read as the rows of its saved views. A listed page the sign-in can no longer open counts as failed and keeps its old text.

The same package is the Notion integration ShipVoice Pro connects: a client signs in to Notion, and on a call an agent may read a picked page, look up a picked database's rows, add a row to the one database the agency allows, and comment on a picked page.

Entry point: `integration.notion`. Depends on `mcp==1.30.0`, pinned exactly. MIT.
