"""HTTP characterization (stdlib only) for the synchronous v1/v2 contract."""
import json
import os
from pathlib import Path
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

EDGE = os.environ.get("HELPDESK_EDGE", "http://localhost:8000").rstrip("/")
CASES = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))


def post(path, payload):
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(EDGE + path, data=encoded, headers={"Content-Type": "application/json"}, method="POST")
    try:
        response = urlopen(req, timeout=29)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.loads(response.read())


class Characterization(unittest.TestCase):
    pass


def scenario(case):
    def test(self):
        status, body = post(case["route"], case["input"])
        self.assertEqual(status, case["status"], body)
        self.assertEqual(body, case["output"])

    return test


for case in CASES:
    setattr(Characterization, f'test_{case["id"]}', scenario(case))


if __name__ == "__main__":
    unittest.main(verbosity=2)
