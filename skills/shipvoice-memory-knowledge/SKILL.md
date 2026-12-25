---
name: shipvoice-memory-knowledge
description: Give a LiveKit agent memory of its callers, or let it answer from documents, with ShipVoice. Use for Mem0, Zep, Notion, Google Drive, and vector databases such as Qdrant, pgvector, Pinecone, Weaviate, MongoDB, Redis or Elastic, or when someone says "remember callers", "answer from our price list", "search our docs during the call", "add RAG to my voice agent". Not for booking, CRM or messaging (use shipvoice-add-plugin) and not for changing how the agent speaks (use shipvoice-registers).
license: MIT
---

# Memory and knowledge

## Goal

The agent remembers a returning caller, or answers from the business's own documents, and says so honestly when it can't.

These are two different things. Pick with the person:

- **Memory** is about one caller, and grows with each call. "They prefer mornings."
- **Knowledge** is about the business, and is the same for every caller. "A cleaning costs $120."

## Before you start

Read `.agents/shipvoice.md` if it exists. If it doesn't, find the entrypoint, the package manager and whether the agent uses a pipeline or a realtime model.

The person types keys into `.env` themselves. Never print one or ask for it in the chat.

## Memory

### Which one

Use the service they already have. If they have neither, both work the same way in the agent: Mem0 (`mem0`, `SHIPVOICE_MEM0_KEY`) or Zep (`zep`, `SHIPVOICE_ZEP_KEY`).

### Which way

| | Swap the agent | Add tools |
| - | - | - |
| Works with | A speech-to-text, LLM and text-to-speech pipeline | Any model, realtime too |
| What leaves the call | **Every caller turn** goes to the service | Only the notes the agent decides to keep |

Tell the person the second row before you choose. For health, legal or money calls, suggest the tools.

**Swap the agent:**

```python
from shipvoice.memory.mem0 import Mem0Agent

agent = Mem0Agent(instructions="You help callers.")
```

For Zep: `from shipvoice.memory.zep import ZepAgent`. A subclass changes its base class. If it has its own `on_user_turn_completed`, that must call `await super().on_user_turn_completed(turn_ctx, new_message)`, or memory never runs.

**Add tools**, inside the entrypoint, once per call:

```python
from shipvoice.memory.mem0 import plugin
from shipvoice.sdk.livekit import tools

agent = Agent(instructions="You help callers.", tools=tools(plugin))
```

### Know the limits

- Memory belongs to the caller's phone number. With no number, or a hidden one, memory is off for that call.
- **A phone number can be faked.** Never use memory to prove who someone is, or read private details back because the number matches.
- One account for several businesses: set `SHIPVOICE_MEM0_SCOPE` or `SHIPVOICE_ZEP_SCOPE` for each, or their callers mix.

### Check it

A console or browser call has no phone number, so memory stays off there. That isn't a bug. Test with two real calls from the same phone, a few minutes apart: say a preference in the first, and ask about it in the second. Ask the person before calling. With no key, the agent still answers and the log names the missing variable.

## Knowledge

### 1. Pick a source and a database

Sources: Notion (`notion`) and Google Drive (`google-drive`). Use the database they already run. If they have Postgres, use `pgvector`. With nothing yet, `qdrant` is a simple start.

Others: `pinecone`, `weaviate`, `mongodb`, `redis`, `elastic`, `azure-search`, `turbopuffer`, `zilliz`, `vectorize`. Read `docs/vectordb/<module>.md` in https://github.com/shipvoicekit/shipvoice for the class name and variables. The modules use underscores, such as `azure_search`.

```bash
uv add "shipvoice[google-drive,qdrant]"
```

### 2. Keys and access

- **Google Drive:** a service account key file, with its path in `GOOGLE_APPLICATION_CREDENTIALS`. Share each folder with the service account's email as Viewer. Keep the key file out of git.
- **Notion:** `SHIPVOICE_NOTION_TOKEN`, an access token from a sign-in to Notion's MCP server.
- **Qdrant:** `SHIPVOICE_QDRANT_URL`, and `SHIPVOICE_QDRANT_API_KEY` on their cloud.
- **pgvector:** `SHIPVOICE_VECTOR_DATABASE_URL`. Then create the table once. This changes their database, so ask first: `python -m shipvoice.vectordb.pgvector.migration`
- **Embeddings:** `OPENAI_API_KEY`, or pass your own `embed=`.

Every caller can hear what is in these documents. Read the list of folders or pages back to the person and get a yes before you copy anything.

### 3. One file for both

```python
# knowledge_base.py
from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.google_drive import GoogleDrive
from shipvoice.vectordb.qdrant import Qdrant


def make_knowledge() -> Knowledge:
    return Knowledge(
        source=GoogleDrive(items=["https://drive.google.com/drive/folders/..."]),
        db=Qdrant(),
    )
```

```python
# sync.py
import asyncio

from dotenv import load_dotenv
from knowledge_base import make_knowledge

load_dotenv()


async def main():
    knowledge = make_knowledge()
    print(await knowledge.sync())
    print(await knowledge.search("How much is a cleaning?"))


asyncio.run(main())
```

Run `python sync.py`. The report counts what was added, updated, removed, unchanged and failed. Look at `failed` and at the total: Drive reads only Google Docs, plain text and Markdown, so PDFs and Sheets are left out. Tell the person which files were skipped.

Then ask it three questions callers really ask. If the right passage doesn't come back, fix the document before you touch the agent.

### 4. Give it to the agent

```python
agent = Agent(
    instructions="You help callers. Look prices up. If it isn't in the documents, say you'll check.",
    tools=make_knowledge().tools(),
)
```

Already have tools? `tools=[*existing, *make_knowledge().tools()]`.

Try it with `python agent.py console --text`: one question the documents answer, and one they don't. The second must not get an invented answer.

### 5. Keep it fresh

Nothing syncs by itself. Run `sync.py` on a schedule, such as a cron job. Only changed files are read again, and a file that is no longer shared is removed.

### Notion, live

To read a page during the call, look up rows or add a lead, use the Notion tools instead: `from shipvoice.knowledge.notion import plugin` with `tools(plugin)`. It uses a different variable, `SHIPVOICE_NOTION_ACCESS_TOKEN`, and lists of what it may reach. **Any caller can hear every column of a listed database.** See https://docs.shipvoice.dev/knowledge/notion.md

## Save and report

Add the choice, the variable names, the sync command and its schedule to `.agents/shipvoice.md`. Tell the person what the agent now remembers or knows, what leaves their system and where it goes, and what you couldn't test.

## Docs

https://docs.shipvoice.dev/memory/mem0.md, /memory/zep.md, /knowledge/google-drive.md, /knowledge/notion.md, /vectordb/qdrant.md, /vectordb/pgvector.md
