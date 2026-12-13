from custom_components.pumpsteer.power_signature import PowerSignature


def feed(detector, start, watts, count=10):
    for i in range(count):
        detector.observe(start + i * 5, watts)


def test_matching_edges_count_completed_run():
    detector = PowerSignature(1800)
    feed(detector, 0, 500)
    feed(detector, 50, 2300)
    assert detector.state is True
    assert detector.starts == 1
    feed(detector, 100, 500)
    assert detector.state is False
    assert detector.completed_runs == 1
    assert detector.diagnostics()["heating_mode"] == "unknown"


def test_unrelated_load_invalidates():
    detector = PowerSignature(1800)
    feed(detector, 0, 500)
    feed(detector, 50, 3500)
    assert detector.starts == 0
    assert detector.state is None


def test_gap_invalidates_active_run():
    detector = PowerSignature(1800)
    feed(detector, 0, 500)
    feed(detector, 50, 2300)
    assert detector.state is True
    detector.observe(200, 500)
    assert detector.state is None
    assert detector.completed_runs == 0
