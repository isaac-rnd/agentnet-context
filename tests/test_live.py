"""Optional checks against real services. Each one runs only when its settings are in the environment.

AGENTNET_LIVE_GITHUB='{"owner":"example","repo":"shop","auth_env":"GIT_AUTH"}' python -m unittest tests.test_live -v

The report holds counts and outcomes. It never holds tokens, names or text.
"""
import json
import os
import unittest

from agentnet import collect
from agentnet.doctor import examine


class TestLive(unittest.TestCase):
    def examine(self, provider):
        settings = os.environ.get("AGENTNET_LIVE_"+provider.upper())
        if not settings:
            self.skipTest("No live settings for "+provider)
        spec = dict(json.loads(settings), id="LIVE", provider=provider)
        report = examine(spec)
        print(json.dumps(report, indent=2))
        self.assertTrue(report["ok"], report)


for name in collect.TYPES:
    setattr(TestLive, "test_"+name, lambda self, provider=name: self.examine(provider))
