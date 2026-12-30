"""Exercise the actual HTTP client using only ephemeral loopback listeners."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from agentnet.providers import embed_batch


class TestProviders(unittest.TestCase):
    def setUp(self):
        calls = self.calls = []
        replies = self.replies = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data = self.rfile.read(int(self.headers["Content-Length"]))
                calls.append((self.path, self.headers, json.loads(data)))
                status, response = replies.pop(0) if replies else (500, {})
                if status is None:
                    return  # Close the socket without an HTTP response.
                self.send_response(status)
                if status == 307:
                    self.send_header("Location", "/redirected")
                self.end_headers()
                if status == 200:
                    self.wfile.write(response if isinstance(response, bytes)
                                     else json.dumps(response).encode())

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.cfg = dict(embedding_port=server.server_port, model="test-v1",
                        query_prefix="question: ", document_prefix="passage: ")

    @patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1", "no_proxy": ""})
    def test_llamacpp_orders_each_batch_and_prefixes_inputs(self):
        self.cfg["embedding_batch_size"] = 2
        self.replies.extend([
            (200, {"data": [{"index": 1, "embedding": [0, 1]},
                            {"index": 0, "embedding": [1, -1.5]}]}),
            (200, {"data": [{"index": 0, "embedding": [2, 0]}]}),
            (200, {"data": [{"index": 0, "embedding": [0, 3]}]}),
        ])
        vectors = embed_batch(["α", "β", "γ"], self.cfg)
        self.assertEqual(vectors, [[1, -1.5], [0, 1], [2, 0]])
        self.assertTrue(all(type(x) is float for v in vectors for x in v))
        self.assertEqual(embed_batch(["why?"], self.cfg, query=True), [[0, 3]])
        self.assertEqual([c[2]["input"] for c in self.calls],
                         [["passage: α", "passage: β"], ["passage: γ"], ["question: why?"]])
        for path, headers, body in self.calls:
            self.assertEqual(path, "/v1/embeddings")
            self.assertEqual(headers["Host"], f"127.0.0.1:{self.cfg['embedding_port']}")
            self.assertEqual(headers["Content-Type"], "application/json")
            self.assertEqual(body["model"], "test-v1")

    def test_ollama_positional_order_and_no_truncation(self):
        cfg = dict(provider="ollama", model="local", embedding_port=self.cfg["embedding_port"])
        self.replies.append((200, {"embeddings": [[1, 0], [0, -1]]}))
        self.assertEqual(embed_batch(["first", "second"], cfg), [[1, 0], [0, -1]])
        path, _, body = self.calls[0]
        self.assertEqual(path, "/api/embed")
        self.assertEqual(body, {"model": "local", "input": ["first", "second"], "truncate": False})

    def test_invalid_inputs_do_not_send_text(self):
        self.assertEqual(embed_batch([], self.cfg), [])
        for change in (dict(provider="remote"), dict(embedding_port=True),
                       dict(embedding_port=65536), dict(embedding_port="8080"),
                       dict(model="  "), dict(document_prefix=None), dict(query_prefix=0),
                       dict(embedding_batch_size=0), dict(embedding_batch_size=True),
                       dict(embedding_batch_size=33)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                embed_batch(["private"], self.cfg | change)
        with self.assertRaises(ValueError):
            embed_batch(["a", None], self.cfg | dict(embedding_batch_size=1))
        self.assertFalse(self.calls)

    def test_invalid_or_ambiguous_indices(self):
        for index in (0, -1, 2, 1.0, True, "1", None):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.replies.append((200, {"data": [{"index": 0, "embedding": [1]},
                                                     {"index": index, "embedding": [2]}]}))
                embed_batch(["a", "b"], self.cfg)

    def test_bad_vectors(self):
        self.cfg["provider"] = "ollama"
        for row in ([], [0, -0.0], [5e-324], [True], ["1"], [None], [[1]], None, "1",
                    [float("nan")], [float("inf")], [10**400], [1] * 32769):
            with self.subTest(row=str(row)[:40]), self.assertRaises(ValueError):
                self.replies.append((200, {"embeddings": [row]}))
                embed_batch(["a"], self.cfg)

    def test_dimension_must_stay_constant_across_batches(self):
        self.cfg.update(provider="ollama", embedding_batch_size=1)
        self.replies.extend([(200, {"embeddings": [[1]]}), (200, {"embeddings": [[1, 2]]})])
        with self.assertRaisesRegex(ValueError, "dimension"):
            embed_batch(["a", "b"], self.cfg)

    def test_incomplete_ollama_batch_aborts_remaining_requests(self):
        self.cfg.update(provider="ollama", embedding_batch_size=2)
        self.replies.append((200, {"embeddings": [[1]]}))
        with self.assertRaisesRegex(ValueError, "one embedding per input"):
            embed_batch(["a", "b", "c"], self.cfg)
        self.assertEqual(len(self.calls), 1)

    def test_bad_responses_fail_without_redirection_or_fallback(self):
        for status, reply in ((None, None), (307, {}), (500, {}), (200, b"bad JSON"), (200, []),
                              (200, {"error": "failure", "data": [{"index": 0, "embedding": [1]}]}),
                              (200, {"data": []}), (200, {"data": [None]}),
                              (200, {"data": [{"index": 0}]}), (200, {"embeddings": [[1]]})):
            with self.subTest(status=status, reply=reply):
                self.replies.append((status, reply))
                before = len(self.calls)
                with self.assertRaises(ValueError):
                    embed_batch(["a"], self.cfg)
                self.assertEqual(len(self.calls), before + 1)
