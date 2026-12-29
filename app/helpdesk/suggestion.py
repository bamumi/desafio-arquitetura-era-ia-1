from .ports import ModelPort
from .schemas import ReplySuggestion, TicketInput


def suggest(ticket: TicketInput, model: ModelPort) -> ReplySuggestion:
    text = model.generate("suggestion", "suggest", ticket.text)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
