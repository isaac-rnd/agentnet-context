def signal_delay(bus, order, minutes):
    if order.express and minutes >= 60:
        bus.publish("orders.delay.v1", order.id)
