from job_radar.feeds import api


def test_public_surface() -> None:
    assert set(api.__all__) == {
        "Ats",
        "Posting",
        "FeedParseError",
        "PARSERS",
        "is_in_israel",
        "reconcile",
        "ReconcileResult",
    }
    assert all(hasattr(api, name) for name in api.__all__)
    assert set(api.PARSERS) == set(api.Ats)
