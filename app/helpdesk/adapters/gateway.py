import json
from collections.abc import Iterator

import httpx

from .. import config
from ..ports import GatewayError


class GatewayClient:
    def __init__(self) -> None:
        self.http = httpx.Client(
            base_url=config.GATEWAY_URL,
            headers={"Authorization": f"Bearer {config.GATEWAY_KEY}"},
            timeout=httpx.Timeout(config.GATEWAY_TIMEOUT),
            limits=httpx.Limits(max_connections=64, max_keepalive_connections=16),
        )

    @staticmethod
    def body(capability: str, task: str, content: str, stream: bool = False) -> dict:
        return {"capability": capability, "message": f"TASK: {task}\n{content}", "stream": stream}

    def generate(self, capability: str, task: str, content: str) -> str:
        try:
            response = self.http.post("/generate", json=self.body(capability, task, content), timeout=50 if capability == "topics" else config.GATEWAY_TIMEOUT)
            response.raise_for_status()
            return response.json()["text"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise GatewayError("Modelo indisponível") from exc

    def stream(self, capability: str, task: str, content: str) -> Iterator[str]:
        try:
            with self.http.stream("POST", "/generate", json=self.body(capability, task, content, True)) as response:
                response.raise_for_status()
                event = ""
                for line in response.iter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        payload = json.loads(line[5:].strip())
                        if event == "error":
                            raise GatewayError("A geração foi interrompida")
                        if event == "end":
                            return
                        if chunk := payload.get("chunk"):
                            yield chunk
                        event = ""
                raise GatewayError("O gateway encerrou a geração sem confirmar o fim")
        except (httpx.HTTPError, ValueError) as exc:
            raise GatewayError("A geração foi interrompida") from exc
