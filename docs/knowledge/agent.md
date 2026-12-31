# Search before every reply: `shipvoice.knowledge.agent`

`KnowledgeAgent` is a LiveKit `Agent` that searches your knowledge with the caller's last words before every reply, and gives the model what it finds. There is no tool for the model to forget to call.

```bash
pip install "shipvoice[livekit,moss]"
```

```python
from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.agent import KnowledgeAgent
from shipvoice.knowledge.notion import Notion
from shipvoice.vectordb.moss import Moss

knowledge = Knowledge(source=Notion(pages=["https://www.notion.so/..."]), db=Moss())
await knowledge.sync()

agent = KnowledgeAgent(instructions="You help callers.", knowledge=knowledge)
```

It works with every vector database. Pass a list to search several sources at once, and `knowledge_tool=True` to also give the model the search tool.

## Why inside `llm_node`

LiveKit starts drafting a reply before the caller has finished speaking, and keeps the draft only if the chat is unchanged when the turn ends. Adding passages in `on_user_turn_completed` changes the chat, so the draft is thrown away on every turn. `KnowledgeAgent` searches inside `llm_node` instead: the search is part of drafting, the draft is kept, and the passages go to the model only, never into the saved history.

In our test (one model, 14 documents, typed questions, Moss), searching inside `llm_node` answered 42 of 42 questions right, with a median reply of 1.34 s. The same search in `on_user_turn_completed` took 1.74 s. As a tool, the model skipped the search on 30 of 42 questions.

On a real Moss account (Dec 31 2026, gpt-4.1-mini, typed questions, 25 questions run 3 times), it answered 74 of 75 right, with a median reply of 454 ms. The passages never reached the saved history.

## When the database is slow

When a call starts, the agent starts loading each database (Moss downloads its index), without holding up the greeting. The first reply waits for that load, up to 2.5 seconds, and this wait does not count against `knowledge_wait`. Past that the reply goes on and the load carries on for the next one. If the load fails, the search loads by itself.

Each reply waits at most `knowledge_wait` seconds (1.5 by default). Past that, or if the database fails, the model is told the search failed, so it says it can't check right now and offers to have a person follow up instead of guessing, and the call carries on. A failed search is tried again on the next reply. A second pass of the model in the same turn, after a tool call, reuses the first search. Logs name the failure's type, never what the caller said.
