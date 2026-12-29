import os

GATEWAY_URL = os.getenv("GATEWAY_URL", "http://gateway:8070")
GATEWAY_KEY = os.environ["GATEWAY_KEY"]
GATEWAY_TIMEOUT = float(os.getenv("GATEWAY_TIMEOUT", "27"))
TICKETS_FILE = os.getenv("TICKETS_FILE", "/data/tickets.jsonl")
TICKETS_PER_CALL = 150
