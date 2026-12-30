import os


def delivery_overdue(minutes):
    threshold = int(os.getenv("OVERDUE_MINUTES", "60"))
    return minutes > threshold
