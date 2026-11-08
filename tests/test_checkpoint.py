from app.graph.checkpoint_spike import run_spike


def test_checkpoint_interrupt_and_resume_with_memory_saver() -> None:
    result = run_spike(thread_id="test-phase0")

    assert result["interrupted"] is True
    assert result["final_state"]["approved"] is True
    assert result["final_state"]["stage"] == "done"
    assert result["final_state"]["draft"].endswith("[approved]")
    assert result["checkpoints"] >= 2


def test_separate_threads_do_not_share_state() -> None:
    first = run_spike(thread_id="thread-a")
    second = run_spike(thread_id="thread-b")

    assert first["thread_id"] != second["thread_id"]
    assert first["final_state"]["stage"] == second["final_state"]["stage"] == "done"
