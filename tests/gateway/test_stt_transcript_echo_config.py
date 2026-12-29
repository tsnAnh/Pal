
from gateway.config import GatewayConfig


def test_stt_echo_transcripts_defaults_to_unset_so_the_surface_decides():
    cfg = GatewayConfig.from_dict({})

    assert cfg.stt_enabled is True
    assert cfg.stt_echo_transcripts is None
    assert cfg.to_dict()["stt_echo_transcripts"] is None


def test_top_level_stt_echo_transcripts_takes_precedence():
    cfg = GatewayConfig.from_dict({
        "stt_echo_transcripts": False,
        "stt": {"echo_transcripts": True},
    })

    assert cfg.stt_echo_transcripts is False


