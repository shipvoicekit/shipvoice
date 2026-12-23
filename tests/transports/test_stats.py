from shipvoice.transports._core.stats import InboundStats, TurnStats


def test_inbound_counts_missing_packets_and_jitter():
    s = InboundStats()
    t = 0.0
    for seq in (1, 2, 3, 6, 7):  # 4 and 5 lost
        s.on_packet(seq, 0.02, now=t)
        t += 0.02 if seq != 3 else 0.06
    d = s.as_dict()
    assert d["missing_packets"] == 2
    assert d["max_gap_ms"] == 60.0
    assert d["jitter_ms"] > 0


def test_turns_pair_user_and_assistant_metrics():
    t = TurnStats()
    t.on_message("user", {"end_of_turn_delay": 0.5, "transcription_delay": 0.2}, "hi")
    t.on_message(
        "assistant",
        {"e2e_latency": 1.1, "llm_node_ttft": 0.3, "tts_node_ttfb": 0.2},
        "hello",
    )
    t.on_message(
        "assistant", {}, ""
    )  # greeting-like message without metrics is skipped
    d = t.as_dict()
    assert d["count"] == 1
    assert d["summary"]["e2e_latency"]["p50_ms"] == 1100.0
    assert d["turns"][0]["end_of_turn_delay"] == 500.0
