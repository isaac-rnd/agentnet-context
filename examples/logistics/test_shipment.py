from shipment import delivery_overdue as is_late


def test_dispatch_clock():
    assert is_late(61)
