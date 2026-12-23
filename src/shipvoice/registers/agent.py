"""Registers in a LiveKit agent: subclass ``RegisterAgent`` instead of ``Agent``.

    class Assistant(RegisterAgent):
        def __init__(self) -> None:
            super().__init__(instructions="You are a friendly receptionist.", rules=RULES)

It also works as a mixin in front of an agent class you already have:
``class Assistant(RegisterAgent, MyAgent)``.

What it does, through LiveKit's own pipeline nodes:

- the caller and topic rules go into the instructions when the agent is made
- ``llm_node``: reads the caller's newest turn for a moment (their words first, then
  the decision model, then their tone), adds that reply's note, and takes the topic
  marker out of the reply, so neither the voice nor the transcript ever has it
- ``stt_node``: with ``tone=True``, reads the voice profile a speech-to-text puts
  in its final transcripts

Limits, plainly: the moment phrases are English only. A realtime model gets the
rules in its instructions but no per-reply moments or markers, because its reply
does not pass through ``llm_node``. Tone needs a speech-to-text that reports a voice
profile in its transcript metadata. The default thresholds are starting values, not
tuned on real calls.
"""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterable, AsyncIterator, Collection
from typing import Any

from livekit.agents import Agent, llm, stt

from .engine import (
    MomentReader,
    Notes,
    caller_kind,
    moment_note,
    moments_on,
    read_moment,
    read_tone,
    strip_marker,
    words,
)
from .settings import Rules


async def _stream(result: Any) -> AsyncIterator[Any]:
    """A node's result as a stream, whichever shape the node returned."""
    if inspect.isawaitable(result):
        result = await result
    if result is None:
        return
    if isinstance(result, AsyncIterable):
        async for item in result:
            yield item
    else:
        yield result


class RegisterAgent(Agent):
    """A LiveKit ``Agent`` that speaks in the register the caller, the topic and the
    moment call for.

    ``rules``: the registers, a ``Rules`` (or any object shaped like one).
    ``returning``: True for a regular caller, so the regular's rule applies.
    ``moment_model``: an optional LiveKit ``llm.DecisionModel`` that reads Upset,
    Confused, In a hurry and Wants a person when the English phrases miss them.
    ``tone``: read moments from the voice profile the speech-to-text reports.
    ``realtime``: the session runs a realtime model, so the instructions carry no
    marker rule. Found by itself when ``llm=`` is a realtime model.
    ``notes``: share one call's notes between the agents of a handoff.
    """

    def __init__(
        self,
        *,
        instructions: str,
        rules: Rules | Any,
        returning: bool = False,
        moment_model: Any = None,
        tone: bool = False,
        realtime: bool | None = None,
        notes: Notes | None = None,
        **kwargs: Any,
    ) -> None:
        if realtime is None:
            realtime = isinstance(kwargs.get("llm"), llm.RealtimeModel)
        self.rules = rules
        self.register_moments = moments_on(rules)
        self.register_topics = {t.id: t.name for t in rules.topics if t.sounds.strip()}
        self.register_tone = tone
        self.register_notes = notes or Notes(caller=caller_kind(returning))
        self.moment_reader = (
            MomentReader(moment_model, self.register_moments.keys())
            if moment_model is not None
            else None
        )
        super().__init__(
            instructions=instructions
            + words(rules, returning=returning, marker=not realtime),
            **kwargs,
        )

    @property
    def register_turns(self) -> list[dict[str, str]]:
        """Each reply's register so far: the caller, and the topic and moment if any."""
        return self.register_notes.turns

    def quiet_reply(self) -> str:
        """Instructions for checking in on a caller who has gone quiet, in the quiet
        register, for ``session.generate_reply(instructions=...)``. The reply is
        noted as Gone quiet. '' when that moment is off."""
        sounds = self.register_moments.get("quiet", "")
        if not sounds:
            return ""
        self.register_notes.moment = "quiet"
        return (
            moment_note("quiet", sounds) + " Check whether the caller is still there."
        )

    def _note_register(self, marker: dict[str, str]) -> None:
        """One reply's register, kept in ``register_turns``."""
        notes = self.register_notes
        turn = {"caller": notes.caller}
        topic = marker.get("topic", "")
        if topic and topic != "none":
            turn["topic"] = topic
            if topic in self.register_topics:
                turn["topic_name"] = self.register_topics[topic]
        moment = notes.moment
        if marker.get("moment") == "hard_news" and "hard_news" in self.register_moments:
            moment = "hard_news"
        if moment:
            turn["moment"] = moment
            if notes.heard and moment == notes.moment:
                turn["heard"] = notes.heard
        notes.moment = ""
        notes.heard = ""
        notes.turns.append(turn)

    def _newest_caller_turn(self, chat_ctx: llm.ChatContext) -> llm.ChatMessage | None:
        if not chat_ctx.items:
            return None
        last = chat_ctx.items[-1]
        if isinstance(last, llm.ChatMessage) and last.role == "user":
            return last
        return None

    async def _model_moment(self, chat_ctx: llm.ChatContext) -> str:
        """The moment the decision model reads on the newest turn, asked only when
        the words mark none."""
        notes, reader = self.register_notes, self.moment_reader
        last = self._newest_caller_turn(chat_ctx)
        if reader is None or last is None or last.id in notes.read:
            return ""
        said = last.text_content or ""
        if read_moment(said, notes.said, self.register_moments.keys()):
            return ""
        before = next(
            (
                item.text_content or ""
                for item in reversed(chat_ctx.items[:-1])
                if isinstance(item, llm.ChatMessage) and item.role == "assistant"
            ),
            "",
        )
        return await reader.read(said, before)

    def _with_moment(
        self, chat_ctx: llm.ChatContext, by_model: str = ""
    ) -> llm.ChatContext:
        """The newest turn read for a moment: the words, then the model, then the
        tone. One that is on adds a note for this reply only."""
        notes = self.register_notes
        last = self._newest_caller_turn(chat_ctx)
        if not self.register_moments or last is None or last.id in notes.read:
            return chat_ctx
        notes.read.add(last.id)
        said = last.text_content or ""
        moment = read_moment(said, notes.said, self.register_moments.keys())
        notes.said.append(said)
        if not moment and by_model in self.register_moments:
            moment, notes.heard = by_model, "model"
        tone, notes.tone = notes.tone, None
        if not moment and tone is not None:
            moment, notes.heard = tone
        if not moment:
            return chat_ctx
        notes.moment = moment
        chat_ctx = chat_ctx.copy()
        chat_ctx.add_message(
            role="system", content=moment_note(moment, self.register_moments[moment])
        )
        return chat_ctx

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: Any,
    ) -> AsyncIterator[Any]:
        """The reply in its register, with the marker taken out."""
        chat_ctx = self._with_moment(chat_ctx, await self._model_moment(chat_ctx))
        reply = _stream(super().llm_node(chat_ctx, tools, model_settings))
        async for chunk in strip_marker(reply, self._note_register):
            yield chunk

    async def stt_node(
        self, audio: AsyncIterable[Any], model_settings: Any
    ) -> AsyncIterator[Any]:
        """The transcripts, unchanged; with ``tone``, each final one's voice profile
        is read for the moment the next reply may be in."""
        on: Collection[str] = self.register_moments.keys()
        async for event in _stream(super().stt_node(audio, model_settings)):
            if (
                self.register_tone
                and isinstance(event, stt.SpeechEvent)
                and event.type == stt.SpeechEventType.FINAL_TRANSCRIPT
                and event.alternatives
            ):
                heard = read_tone(event.alternatives[0].metadata, on)
                if heard is not None:
                    self.register_notes.tone = heard
            yield event
