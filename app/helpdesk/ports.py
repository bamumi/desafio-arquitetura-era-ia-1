from collections.abc import Iterator
from typing import Protocol


class GatewayError(RuntimeError):
    """A chamada não produziu um resultado válido dentro do contrato."""


class ModelPort(Protocol):
    def generate(self, capability: str, task: str, content: str) -> str: ...

    def stream(self, capability: str, task: str, content: str) -> Iterator[str]: ...
