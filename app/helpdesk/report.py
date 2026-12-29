from fastapi import HTTPException

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from . import config, tickets
from .ports import ModelPort
from .schemas import PeriodInput, Topic, TopicsReport


def topics(
    period: PeriodInput, model: ModelPort, *, parallel: bool = False,
    progress: Callable[[int, int], None] = lambda _current, _total: None,
) -> TopicsReport:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")

    selected = tickets.in_period(period.start, period.end)

    batches = [selected[i:i + config.TICKETS_PER_CALL] for i in range(0, len(selected), config.TICKETS_PER_CALL)]
    totals: dict[str, dict] = {}

    def call(batch):
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        return json.loads(model.generate("topics", "topics", content))

    def merge(answers):
        processed = 0
        progress(0, len(selected))
        for batch, answer in zip(batches, answers, strict=True):
            for item in answer["topics"]:
                current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
                current["count"] += item["count"]
                current["examples"] = (current["examples"] + item["examples"])[:3]
            processed += len(batch)
            progress(processed, len(selected))

    if parallel and batches:
        # Respeita a janela do modelo e mantém a agregação determinística.
        pool = ThreadPoolExecutor(max_workers=10)
        pending = [pool.submit(call, batch) for batch in batches]
        try:
            merge(future.result() for future in pending)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    else:
        merge(map(call, batches))

    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)
