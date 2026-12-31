def forward_event(topic, recipient):
    if topic == "orders.delay.v1":
        recipient.page()


def test_delay_routing():
    from unittest.mock import Mock
    recipient = Mock()
    forward_event("orders.delay.v1", recipient)
    recipient.page.assert_called_once_with()
