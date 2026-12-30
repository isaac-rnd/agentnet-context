from returns import return_allowed


def test_standard():
    assert return_allowed(14, "north", False, False, False)
    assert not return_allowed(15, "north", False, False, False)
