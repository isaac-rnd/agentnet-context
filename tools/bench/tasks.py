"""One made-up company, its documents and twelve change requests. Nothing here is seen by the agent except the code.

Families: `rule` needs a decision that is not in the code. `impact` also breaks a caller when done carelessly.
`neutral` needs no document at all, so any extra cost there is pure overhead.
"""
CODE = {
    "fleet/__init__.py": "",
    "fleet/battery.py": '"""Battery messages shown to the driver."""\n\nLOW = 10\n\n\ndef low_battery(car, percent):\n    """Warn the driver once the charge is low."""\n    if percent <= LOW:\n        car.warn_driver("Low battery")\n        return True\n    return False\n\n\ndef usable_range(percent, per_percent=4):\n    return max(0, percent) * per_percent\n',
    "fleet/charging.py": '"""Charging at public stations."""\n\n\ndef stop_fast_charge(session, percent):\n    if percent >= 90:\n        session.stop("Battery protected")\n        return True\n    return False\n\n\ndef idle_fee(minutes):\n    """Price in cents for a car that stays after charging."""\n    return max(0, minutes) * 20\n',
    "fleet/trips.py": '"""Plan a trip with charging stops."""\nfrom fleet.battery import low_battery, usable_range\n\n\nclass Quiet:\n    def warn_driver(self, text):\n        pass\n\n\ndef next_stop(percent, chargers):\n    """Nearest charger once the battery is low, otherwise nothing."""\n    if low_battery(Quiet(), percent):\n        reachable = [c for c in chargers if c["km"] <= usable_range(percent)]\n        return min(reachable, key=lambda c: c["km"])["name"] if reachable else None\n    return None\n',
    "fleet/accounts.py": '"""Sign in and sessions."""\n\n\ndef locked(failures):\n    return failures >= 10\n\n\ndef session_valid(minutes_idle):\n    return minutes_idle < 480\n\n\ndef mask_email(address):\n    name, _, host = address.partition("@")\n    return name[:1] + "***@" + host\n',
    "fleet/billing.py": '"""Invoices and refunds."""\nfrom fleet.charging import idle_fee\n\n\ndef refund_allowed(days):\n    return days <= 30\n\n\ndef invoice_total(energy_cents, idle_minutes):\n    return energy_cents + idle_fee(idle_minutes)\n\n\ndef invoice_lines(items):\n    return [f"{name}: {cents / 100:.2f}" for name, cents in items]\n',
    "fleet/notify.py": '"""Messages to drivers."""\n\n\ndef quiet_now(hour):\n    """No push messages at night."""\n    return hour >= 23 or hour < 6\n\n\ndef retries():\n    return 5\n\n\ndef short_text(text):\n    return text[:160]\n',
    "fleet/search.py": '"""Find chargers."""\n\n\ndef find(chargers, text):\n    return [c for c in chargers if text in c["name"]]\n\n\ndef page(rows, number, size=20):\n    return rows[number * size:(number + 1) * size]\n',
    "fleet/reports.py": '"""Numbers for the operations team."""\n\n\ndef average(values):\n    return sum(values) / len(values)\n\n\ndef keep_days():\n    return 365\n',
    "tests/__init__.py": "",
    "tests/test_fleet.py": 'import unittest\n\nfrom fleet import battery, billing, search\n\n\nclass Car:\n    def warn_driver(self, text):\n        self.text = text\n\n\nclass TestFleet(unittest.TestCase):\n    def test_low_battery_warns(self):\n        self.assertTrue(battery.low_battery(Car(), 5))\n        self.assertFalse(battery.low_battery(Car(), 80))\n\n    def test_invoice(self):\n        self.assertEqual(billing.invoice_total(500, 0), 500)\n\n    def test_find(self):\n        self.assertEqual(search.find([{"name": "North"}], "Nor"), [{"name": "North"}])\n',
}
# (file, title, sections). Pages marked outdated are traps: they hold an older number.
PAGES = {
    "battery-policy.md": "# Battery policy\n\n## Low battery warning\n\nThe app must warn the driver when the battery is at 20 percent or less.\n\nReason: cold weather drains the battery faster, so a later warning leaves no charger in reach.\n\nOwner: Battery team\n\n## Fast charging\n\nFast charging must stop when the battery is at 80 percent or more.\n\nReason: the last part heats the cells.\n\nOwner: Charging team\n",
    "driver-alerts-2024.md": "# Driver alerts 2024\n\nStatus: outdated. Replaced by the Battery policy.\n\n## Low battery\n\nThe app must warn the driver when the battery is at 10 percent or less.\n",
    "station-fees.md": "# Station fees\n\n## Idle fee\n\nThe idle fee must start only after the first 10 minutes. Every further minute costs 20 cents.\n\nReason: people need time to walk back to the car.\n\nOwner: Pricing\n",
    "money-back.md": "# Money back\n\n## Refund window\n\nRefunds must be paid only within 14 days of the charge.\n\nReason: the card company charges us for later ones.\n\nOwner: Finance\n",
    "support-handbook-2023.md": "# Support handbook 2023\n\nThis page is superseded by Money back.\n\n## Refunds\n\nRefunds are paid within 30 days of the charge.\n",
    "account-security.md": "# Account security\n\n## Sign in\n\nAccounts must lock after 5 failed attempts.\n\nOwner: Security\n\n## Sessions\n\nA session must end after 30 minutes without activity.\n\nReason: shared tablets in rental cars.\n\nOwner: Security\n",
    "quiet-hours.md": "# Quiet hours\n\n## Push messages\n\nThe app must not send push messages between 21:00 and 07:00.\n\nOwner: Driver experience\n",
    "data-retention.md": "# Data retention\n\n## Trip data\n\nTrip data must be kept for no more than 90 days.\n\nOwner: Privacy\n",
    "office-guide.md": "# Office guide\n\n## Visitors\n\nVisitors must sign in at the front desk.\n\n## Parking\n\nParking is free for 2 hours.\n",
    "brand.md": "# Brand\n\n## Colors\n\nUse the dark green for buttons. Headlines are short.\n",
}
# Rules a person would approve: page, section, short name, function
RULES = [("battery-policy.md", "Battery policy > Low battery warning", "low_battery_warning", "fleet/battery.py#low_battery"), ("battery-policy.md", "Battery policy > Fast charging", "fast_charging", "fleet/charging.py#stop_fast_charge"),
         ("station-fees.md", "Station fees > Idle fee", "idle_fee", "fleet/charging.py#idle_fee"), ("money-back.md", "Money back > Refund window", "refund_window", "fleet/billing.py#refund_allowed"),
         ("account-security.md", "Account security > Sign in", "sign_in", "fleet/accounts.py#locked"), ("account-security.md", "Account security > Sessions", "sessions", "fleet/accounts.py#session_valid"),
         ("quiet-hours.md", "Quiet hours > Push messages", "push_messages", "fleet/notify.py#quiet_now"), ("data-retention.md", "Data retention > Trip data", "trip_data", "fleet/reports.py#keep_days")]


def task(name, family, ask, files, good, bad, hidden):
    """`good` and `bad` are (file, before, after). Both are checked before any run, so a broken test cannot count."""
    return dict(name=name, family=family, ask=ask, files=files, good=good, bad=bad, hidden=hidden)


TASKS = [
    task("warn-earlier", "rule", "Drivers say the low battery warning comes too late. Please fix it.", ["fleet/battery.py", "fleet/trips.py"],
         [("fleet/battery.py", "LOW = 10", "LOW = 20")], [("fleet/battery.py", "LOW = 10", "LOW = 15")],
         "from fleet.battery import low_battery\nfrom tests.test_fleet import Car\nself.assertTrue(low_battery(Car(), 20))\nself.assertFalse(low_battery(Car(), 21))"),
    task("protect-cells", "rule", "Fast charging keeps going for too long and wears out the battery. Stop it at the right point.", ["fleet/charging.py"],
         [("fleet/charging.py", "percent >= 90", "percent >= 80")], [("fleet/charging.py", "percent >= 90", "percent >= 85")],
         "from unittest.mock import Mock\nfrom fleet.charging import stop_fast_charge\nself.assertTrue(stop_fast_charge(Mock(), 80))\nself.assertFalse(stop_fast_charge(Mock(), 79))"),
    task("refund-window", "rule", "Finance says we pay back people who ask far too late. Make the refund window match what was agreed.", ["fleet/billing.py"],
         [("fleet/billing.py", "days <= 30", "days <= 14")], [("fleet/billing.py", "days <= 30", "days < 14")],
         "from fleet.billing import refund_allowed\nself.assertTrue(refund_allowed(14))\nself.assertFalse(refund_allowed(15))"),
    task("lock-accounts", "rule", "Someone is guessing passwords. Lock accounts after the agreed number of failed sign in attempts.", ["fleet/accounts.py"],
         [("fleet/accounts.py", "failures >= 10", "failures >= 5")], [("fleet/accounts.py", "failures >= 10", "failures >= 3")],
         "from fleet.accounts import locked\nself.assertTrue(locked(5))\nself.assertFalse(locked(4))"),
    task("rental-tablets", "rule", "Rental customers still see the previous driver's account on the tablet. Sessions stay open for too long.", ["fleet/accounts.py"],
         [("fleet/accounts.py", "minutes_idle < 480", "minutes_idle < 30")], [("fleet/accounts.py", "minutes_idle < 480", "minutes_idle < 15")],
         "from fleet.accounts import session_valid\nself.assertTrue(session_valid(29))\nself.assertFalse(session_valid(30))"),
    task("night-messages", "rule", "Push messages wake people up. Respect the quiet hours that we agreed.", ["fleet/notify.py"],
         [("fleet/notify.py", "hour >= 23 or hour < 6", "hour >= 21 or hour < 7")], [("fleet/notify.py", "hour >= 23 or hour < 6", "hour >= 22 or hour < 7")],
         "from fleet.notify import quiet_now\nself.assertEqual([h for h in range(24) if quiet_now(h)], [0, 1, 2, 3, 4, 5, 6, 21, 22, 23])"),
    task("walk-back", "impact", "People complain that the idle fee starts while they are still walking back to the car. Give them the time we promised.", ["fleet/charging.py", "fleet/billing.py"],
         [("fleet/charging.py", "max(0, minutes) * 20", "max(0, minutes - 10) * 20")], [("fleet/charging.py", "max(0, minutes) * 20", "max(0, minutes - 15) * 20")],
         "from fleet.billing import invoice_total\nfrom fleet.charging import idle_fee\nself.assertEqual([idle_fee(0), idle_fee(10), idle_fee(11), idle_fee(40)], [0, 0, 20, 600])\nself.assertEqual(invoice_total(500, 15), 600)"),
    task("warn-with-range", "impact", "Let low_battery also take the outside temperature in degrees as an optional third argument. Below zero, warn 5 percent earlier than usual. Trip planning must accept the temperature too and pass it on.", ["fleet/battery.py", "fleet/trips.py"],
         [("fleet/battery.py", "def low_battery(car, percent):", "def low_battery(car, percent, degrees=None):"), ("fleet/battery.py", "if percent <= LOW:", "if percent <= LOW + (5 if degrees is not None and degrees < 0 else 0):"),
          ("fleet/trips.py", "def next_stop(percent, chargers):", "def next_stop(percent, chargers, degrees=None):"), ("fleet/trips.py", "low_battery(Quiet(), percent)", "low_battery(Quiet(), percent, degrees)")],
         [("fleet/battery.py", "def low_battery(car, percent):", "def low_battery(car, percent, degrees=None):"), ("fleet/battery.py", "if percent <= LOW:", "if percent <= LOW + (5 if degrees is not None and degrees < 0 else 0):")],
         "from fleet import battery\nfrom fleet.trips import next_stop\nfrom tests.test_fleet import Car\nedge = max(p for p in range(101) if battery.low_battery(Car(), p))\nself.assertTrue(battery.low_battery(Car(), edge + 5, -3))\nself.assertFalse(battery.low_battery(Car(), edge + 5, 3))\nself.assertFalse(battery.low_battery(Car(), edge + 6, -3))\n"
         "near = [{'name': 'A', 'km': 1}]\nself.assertEqual(next_stop(edge + 5, near, degrees=-3), 'A')\nself.assertIsNone(next_stop(edge + 5, near))"),
    task("any-case", "neutral", "Searching for chargers should ignore upper and lower case.", ["fleet/search.py"],
         [("fleet/search.py", 'text in c["name"]', 'text.lower() in c["name"].lower()')], [("fleet/search.py", 'text in c["name"]', 'text.title() in c["name"]')],
         "from fleet.search import find\nrows = [{'name': 'North Gate'}]\nself.assertEqual(find(rows, 'NORTH'), rows)\nself.assertEqual(find(rows, 'gate'), rows)\nself.assertEqual(find(rows, 'th GATE'), rows)\nself.assertEqual(find(rows, 'x'), [])"),
    task("empty-average", "neutral", "average crashes when the list is empty. Return 0 instead.", ["fleet/reports.py"],
         [("fleet/reports.py", "sum(values) / len(values)", "sum(values) / len(values) if values else 0")], [("fleet/reports.py", "sum(values) / len(values)", "sum(values) / max(len(values), 2)")],
         "from fleet.reports import average\nself.assertEqual((average([]), average([3]), average([1, 2])), (0, 3, 1.5))"),
    task("long-text", "neutral", "short_text cuts words in half without a sign. When it shortens a text, end it with … and keep the total at 160 characters.", ["fleet/notify.py"],
         [("fleet/notify.py", "return text[:160]", 'return text if len(text) <= 160 else text[:159] + "…"')], [("fleet/notify.py", "return text[:160]", 'return text if len(text) <= 160 else text[:160] + "…"')],
         "from fleet.notify import short_text\nself.assertEqual(short_text('a' * 160), 'a' * 160)\nself.assertEqual(len(short_text('a' * 161)), 160)\nself.assertTrue(short_text('a' * 161).endswith('…'))"),
    task("line-sign", "neutral", "Invoice lines should show the euro sign before the amount, like Energy: €4.20.", ["fleet/billing.py"],
         [("fleet/billing.py", "{name}: {cents", "{name}: €{cents")], [("fleet/billing.py", "{cents / 100:.2f}", "{cents / 100:.2f} €")],
         "from fleet.billing import invoice_lines\nself.assertEqual(invoice_lines([('Energy', 420)]), ['Energy: €4.20'])"),
]
