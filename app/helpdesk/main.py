from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from . import classification, extraction, suggestion
from .adapters.gateway import GatewayClient
from .ports import GatewayError
from .jobs import Reports
from .schemas import (Classification, OrderData, PeriodInput, TicketInput,
                      TopicsReport)

app = FastAPI(title="Helpdesk")
model = GatewayClient()
reports = Reports(model)


@app.exception_handler(GatewayError)
async def unavailable(_request: Request, error: GatewayError):
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(ticket, model)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput):
    return StreamingResponse(
        suggestion.stream_suggestion(ticket, model), media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket, model)


@app.post("/reports/topics", status_code=202)
async def topics_report(period: PeriodInput):
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")
    key = reports.enqueue(period)
    return JSONResponse(
        status_code=202, content={"state": "pending"},
        headers={"Location": f"/reports/topics/status/{key}", "Retry-After": "5"},
    )


def get_job(key):
    job = reports.jobs.get(key)
    if job is None:
        raise HTTPException(status_code=404, detail="Relatório desconhecido")
    return job


@app.get("/reports/topics/status/{key}")
async def report_status(key: str):
    job = get_job(key)
    if job.state == "done":
        return RedirectResponse(f"/reports/topics/{key}", status_code=303)
    if job.state == "failed":
        return {"state": "failed", "reason": job.reason}
    return {"state": job.state, "progress": job.progress}


@app.get("/reports/topics/{key}")
async def report_result(key: str) -> TopicsReport:
    job = get_job(key)
    if job.state != "done":
        raise HTTPException(status_code=409, detail="Relatório não concluído")
    return job.result
