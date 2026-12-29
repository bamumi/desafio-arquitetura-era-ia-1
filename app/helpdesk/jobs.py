import asyncio
import logging
from dataclasses import dataclass
from uuid import uuid4

from .ports import GatewayError, ModelPort
from .report import topics
from .schemas import PeriodInput, TopicsReport


@dataclass
class Job:
    state: str = "pending"
    reason: str | None = None
    result: TopicsReport | None = None
    progress: str = "0/0"


class Reports:
    def __init__(self, model: ModelPort):
        self.model = model
        self.jobs: dict[str, Job] = {}
        self.tasks: set[asyncio.Task] = set()
        self.slots = asyncio.Semaphore(2)

    def enqueue(self, period: PeriodInput) -> str:
        if len(self.tasks) >= 16:
            raise GatewayError("Fila de relatórios cheia. Tente novamente mais tarde.")
        key = uuid4().hex
        job = self.jobs[key] = Job()
        task = asyncio.create_task(self._run(job, period))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return key

    async def _run(self, job: Job, period: PeriodInput) -> None:
        try:
            async with asyncio.timeout(55):
                async with self.slots:
                    job.state = "running"
                    job.result = await asyncio.to_thread(
                        topics, period, self.model, parallel=True,
                        progress=lambda current, total: setattr(job, "progress", f"{current}/{total}"),
                    )
            job.state = "done"
        except TimeoutError:
            job.reason = "Prazo de geração do relatório excedido"
            job.state = "failed"
        except Exception:
            logging.getLogger(__name__).exception("Falha na geração do relatório")
            job.reason = "Não foi possível processar todos os lotes com os modelos disponíveis"
            job.state = "failed"
