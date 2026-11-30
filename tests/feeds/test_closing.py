from job_radar.feeds.closing import CLOSE_AFTER_MISSED_RUNS, ReconcileResult, reconcile


def test_default_threshold_is_two() -> None:
    assert CLOSE_AFTER_MISSED_RUNS == 2


def test_missed_once_stays_open() -> None:
    result = reconcile({"a": 0, "b": 0}, {"b"})
    assert result.misses == {"a": 1, "b": 0}
    assert result.to_close == frozenset()


def test_missed_twice_is_closed() -> None:
    result = reconcile({"a": 1, "b": 0}, {"b"})
    assert result.misses["a"] == 2
    assert result.to_close == frozenset({"a"})


def test_seen_again_after_one_miss_resets() -> None:
    result = reconcile({"a": 1}, {"a"})
    assert result.misses == {"a": 0}
    assert result.to_close == frozenset()


def test_new_ids_are_detected() -> None:
    result = reconcile({"a": 0}, {"a", "b", "c"})
    assert result.new_ids == frozenset({"b", "c"})
    assert "b" not in result.misses


def test_custom_threshold() -> None:
    assert reconcile({"a": 0}, set(), threshold=1).to_close == frozenset({"a"})
    assert reconcile({"a": 2}, set(), threshold=4).to_close == frozenset()
    assert reconcile({"a": 3}, set(), threshold=4).to_close == frozenset({"a"})


def test_empty_fetch_only_raises_counts() -> None:
    result = reconcile({"a": 0, "b": 0}, set())
    assert result.misses == {"a": 1, "b": 1}
    assert result.to_close == frozenset()
    assert result.new_ids == frozenset()


def test_nothing_open_and_nothing_fetched() -> None:
    assert reconcile({}, set()) == ReconcileResult({}, frozenset(), frozenset())
