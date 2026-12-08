"""Transcript-rotating compression when each turn runs out of process."""

from tests.gateway.test_session_mutation_compress import run_compress_case


def test_managed_rotating_compress_preserves_history_and_admission_owner(tmp_path):
    run_compress_case(tmp_path, 'managed', False)
