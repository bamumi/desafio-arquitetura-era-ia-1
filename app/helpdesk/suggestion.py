import json
from collections.abc import Iterator

from .ports import GatewayError, ModelPort
from .schemas import ReplySuggestion, TicketInput


def suggest(ticket: TicketInput, model: ModelPort) -> ReplySuggestion:
    text = model.generate("suggestion", "suggest", ticket.text)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)


def stream_suggestion(ticket: TicketInput, model: ModelPort) -> Iterator[str]:
    try:
        for chunk in model.stream("suggestion", "suggest", ticket.text):
            yield f"data: {json.dumps({'chunk': chunk}, ensure_ascii=False)}\n\n"
    except GatewayError:
        payload = {"ticket_id": ticket.ticket_id, "message": "A geração foi interrompida"}
        yield f"event: error\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
    else:
        yield f"event: end\ndata: {json.dumps({'ticket_id': ticket.ticket_id})}\n\n"
