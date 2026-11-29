import job_radar


def test_version_is_string() -> None:
    assert isinstance(job_radar.__version__, str)
