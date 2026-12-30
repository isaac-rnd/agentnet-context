def register_alerts(bus, notify):
    bus.subscribe("orders.delay.v1", notify)
