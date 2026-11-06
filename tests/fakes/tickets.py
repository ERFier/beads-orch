"""In-memory `TicketRepository.commit`: the state dict is the store; nothing touches the disk."""

from __future__ import annotations

from beads_orch.core.units import TicketRecord
from beads_orch.store.tickets import StateTickets


class MemoryTickets(StateTickets):
    """`StateTickets` whose `commit` is `put` plus a read back, without saving to disk."""

    def commit(self, record: TicketRecord) -> TicketRecord:
        self.put(record)
        stored = self.get(record.ref.db, record.ref.key)
        if stored is None:
            raise RuntimeError("record gone after put")
        return stored
