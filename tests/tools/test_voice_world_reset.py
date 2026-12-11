"""The join entry points preserve voice sequence history while a session stays connected."""

from native_slice import ROOT, definition


COOP = ROOT / "engine/src/xrGame/coop"


def test_prepared_travel_keeps_the_voice_stream():
    prepared = definition(COOP / "coop_join_transition_load.cpp", "void client_prepared(")
    assert "sync::reset_world();" in prepared


def test_session_reset_message_keeps_the_voice_stream():
    rejoin = definition(COOP / "coop_join.cpp", "void client_on_session_reset(")
    assert "sync::reset_world();" in rejoin


def test_voice_sequence_resets_only_with_the_session():
    sync = COOP / "coop_sync.cpp"
    common_reset = definition(sync, "const Step kReset[]")
    assert "&presence::reset," in common_reset
    assert "&voice::reset" not in common_reset
    assert "voice::reset()" not in definition(COOP / "coop_presence.cpp", "void reset()")
    assert "voice::reset_world();" in definition(sync, "void reset_world()")
    assert "&voice::reset," in definition(sync, "const Step kSessionStart[]")
    assert "voice::reset();" in definition(sync, "void reset()")

    voice = COOP / "coop_voice.cpp"
    world_reset = definition(voice, "void reset_world()")
    session_reset = definition(voice, "void reset()")
    assert "g_audio_by_peer.clear();" in world_reset
    assert "reset_world();" in session_reset
    for session_state in ("g_tx_sequence", "g_input_sequences", "g_last_sequence", "g_voice_stream_generation"):
        assert session_state not in world_reset
        assert session_state in session_reset
