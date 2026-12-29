"""Smoke de contrato e resiliência do simulador. Rode contra um laboratório dedicado."""
import http.client
import json
import os
import time
import unittest
from urllib.parse import urlsplit

EDGE = os.getenv("HELPDESK_EDGE", "http://127.0.0.1:8000")
FAKE = os.getenv("HELPDESK_FAKE", "http://127.0.0.1:8090")
GATEWAY = os.getenv("HELPDESK_GATEWAY", "http://127.0.0.1:8070")
TICKET = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}
PERIOD = {"start": "2026-08-01", "end": "2026-08-31"}
T = time.monotonic


def request(base, path, value=None, headers=None, stream=False):
    url = urlsplit(base)
    conn = http.client.HTTPConnection(url.hostname, url.port, timeout=19)
    head = {"Content-Type": "application/json", **(headers or {})}
    conn.request("POST" if value is not None else "GET", path, json.dumps(value) if value is not None else None, head)
    response = conn.getresponse()
    if stream:
        return conn, response
    try:
        raw = response.read()
        return response.status, {key.lower(): value for key, value in response.getheaders()}, json.loads(raw) if raw else None
    finally:
        conn.close()


class Acceptance(unittest.TestCase):
    def reset(self):
        self.assertEqual(request(FAKE, "/admin/reset", {})[0], 200)

    def setUp(self):
        self.reset()
        self.addCleanup(self.reset)

    def provider_failure(self, provider, mode, model=None):
        self.assertEqual(request(FAKE, "/admin/failures", {
            "provider": provider, "mode": mode, **({"model": model} if model else {}),
        })[0], 200)

    def calls(self):
        return request(FAKE, "/admin/calls")[2]

    def report(self, expected_failure=False):
        start = T()
        status, headers, _ = request(EDGE, "/reports/topics", PERIOD)
        self.assertEqual(status, 202)
        self.assertLessEqual(T() - start, 1)
        self.assertEqual(headers["retry-after"], "5")
        path = headers["location"]
        while T() - start < 60:
            code, h, data = request(EDGE, path)
            if code == 303:
                self.assertFalse(expected_failure)
                self.assertEqual(request(EDGE, h["location"])[2]["total_tickets"], 5000)
                return
            self.assertEqual(code, 200)
            if data["state"] == "failed":
                self.assertTrue(expected_failure, data)
                self.assertTrue(data["reason"])
                return
            self.assertIn(data["state"], ("pending", "running"))
            time.sleep(.25)
        self.assertTrue(False, "Relatório sem resultado ou falha no prazo")

    def stream(self, should_fail=False):
        start = T()
        conn, response = request(EDGE, "/tickets/reply-suggestion", TICKET, stream=True)
        try:
            self.assertEqual(response.status, 200)
            self.assertIn("text/event-stream", response.getheader("Content-Type"))
            first = response.readline().decode()
            first_at = T() - start
            self.assertTrue(first.startswith("data: ") and json.loads(first[6:]).get("chunk"), first)
            tail = response.read().decode()
            elapsed = T() - start
            self.assertLessEqual(first_at, 1.5)
            if should_fail:
                self.assertIn("event: error", tail)
                self.assertNotIn("event: end", tail)
            else:
                self.assertIn("event: end", tail)
                self.assertLess(first_at, elapsed / 2)
            return first_at, elapsed
        finally:
            conn.close()

    def test_normal(self):
        start = T()
        status, _, out = request(EDGE, "/tickets/classification", TICKET)
        elapsed = T() - start
        self.assertEqual((status, out["category"], out["priority"]), (200, "delivery", "high"))
        self.assertLessEqual(elapsed, 3)
        first, total = self.stream()
        status, _, data = request(EDGE, "/tickets/extraction", TICKET)
        self.assertEqual((status, data["order_number"]), (200, "#481516"))
        self.report()
        print(f"F1={elapsed:.3f}s F2 primeiro={first:.3f}s total={total:.3f}s F3=5000", flush=True)

    def test_midstream_error(self):
        self.provider_failure("anthropic", "midstream_error", "claude-fake-large")
        self.stream(should_fail=True)

    def test_two_providers_unavailable_report(self):
        self.provider_failure("openai", "error_500")
        self.provider_failure("anthropic", "error_500")
        self.report(expected_failure=True)

    def test_timeout_and_equivalent(self):
        self.provider_failure("openai", "timeout", "gpt-fake-large")
        start = T()
        status, _, _ = request(EDGE, "/tickets/classification", TICKET)
        self.assertIn(status, (200, 503))
        self.assertLessEqual(T() - start, 15)
        self.reset()
        self.provider_failure("openai", "error_500", "gpt-fake-large")
        self.assertEqual(request(EDGE, "/tickets/extraction", TICKET)[0], 200)

    def test_two_large_models_unavailable(self):
        self.provider_failure("openai", "error_500", "gpt-fake-large")
        self.provider_failure("anthropic", "error_500", "claude-fake-large")
        self.assertEqual(request(EDGE, "/tickets/classification", TICKET)[0], 200)
        self.stream()
        self.report()
        self.assertEqual(request(EDGE, "/tickets/extraction", TICKET)[0], 503)

    def test_governance(self):
        body = {"capability": "classification", "message": f"TASK: classify\n{TICKET['text']}"}
        before = self.calls()
        budget = os.getenv("GATEWAY_BUDGET_KEY", "helpdesk-budget-local")
        self.assertEqual(request(GATEWAY, "/generate", body, {"Authorization": f"Bearer {budget}"})[0], 429)
        self.assertEqual(self.calls(), before)
        rate = os.getenv("GATEWAY_RATE_KEY", "helpdesk-rate-local")
        auth = {"Authorization": f"Bearer {rate}"}
        self.assertEqual(request(GATEWAY, "/generate", body, auth)[0], 200)
        after = self.calls()
        self.assertEqual(request(GATEWAY, "/generate", body, auth)[0], 429)
        self.assertEqual(self.calls(), after)


if __name__ == "__main__":
    unittest.main(verbosity=2)
