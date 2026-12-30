from contextlib import closing
import hmac
from http.client import HTTPConnection
import importlib.util
from threading import Event, Thread
from unittest import skipUnless
from unittest.mock import patch

from agentnet.background import listener, run
from agentnet.store import sync
from tests.test_engine import Fixture


class Background(Fixture):
    def test_signed_delivery(self):
        wake = Event()
        key = b"x"*32
        with listener(0, wake, key) as port:
            def send(body, signing, event="push"):
                headers = {"X-Hub-Signature-256":"sha256="+hmac.digest(signing, body, "sha256").hex(),
                           "X-GitHub-Event":event}
                with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as client:
                    client.request("POST", "/hooks/github", body=body, headers=headers)
                    return client.getresponse().status
            self.assertEqual(send(b"{}", b"wrong"), 403)
            self.assertEqual(send(b"bad", key), 400)
            self.assertEqual(send(b"{}", key, "ping"), 204)
            self.assertFalse(wake.is_set())
            self.assertEqual(send(b"{}", key), 202)
            self.assertTrue(wake.is_set())
            wake.clear()
            self.assertEqual(send(b"{}", key), 204)
            self.assertFalse(wake.is_set())

    @skipUnless(importlib.util.find_spec("watchfiles"), "install the events extra")
    def test_real_edit(self):
        started, changed, stop = Event(), Event(), Event()
        def refresh(path):
            result = sync(path)
            started.set()
            if result["changed"] == 1:
                changed.set()
            return result
        with patch("agentnet.background.sync", side_effect=refresh), patch("builtins.print"):
            watcher = Thread(target=run,args=(self.path,300,True,None,stop), daemon=True)
            watcher.start()
            try:
                self.assertTrue(started.wait(6))
                (self.root / "records/policy.md").write_text("Policy changed by operator")
                self.assertTrue(changed.wait(8))
                self.assertEqual(self.brief()["status"],"clarify")
            finally:
                stop.set()
                watcher.join(5)
            self.assertFalse(watcher.is_alive())
