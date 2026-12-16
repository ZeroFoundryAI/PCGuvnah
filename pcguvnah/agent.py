"""Optional stdio MCP. One shared reservation book per server process."""

import secrets
import threading
import time

from .policy import Need, Policy
from .telemetry import snapshot
from .signals import extra_hold, live


class Reservations:
    def __init__(self, policy=None, read=None, clock=time.monotonic, signal=live):
        self.signal = signal
        self.lock = threading.Lock()
        self.active = {}
        self.clock = clock
        self.read = read or (lambda gpu: snapshot(gpu, interval=0.2))
        self.policy = policy or Policy()

    def purge(self):
        now = self.clock()
        self.active = {k: v for k, v in self.active.items() if v[1] > now}

    def request(self, threads, ram, vram, seconds, foreground=False):
        need = Need(threads, ram, vram, foreground=foreground)
        if type(seconds) is not int or not 1 <= seconds <= 300:
            raise ValueError("Lease must last 1 to 300 seconds")
        with self.lock:
            state = self.read(bool(vram))
            self.purge()
            self.policy.observe(state)
            reason = self.policy.hold(
                state, need, [entry[0] for entry in self.active.values()]
            )
            reason = reason or extra_hold(
                self.policy.slots,
                need,
                [entry[0] for entry in self.active.values()],
                self.signal(),
            )
            if reason:
                return {"granted": False, "reason": reason}
            key = secrets.token_hex(16)
            self.active[key] = (need, self.clock() + seconds)
            return {"granted": True, "lease": key, "seconds": seconds}

    def release(self, key):
        with self.lock:
            self.purge()
            return self.active.pop(key, None) is not None


def serve():
    from mcp.server.fastmcp import FastMCP

    app = FastMCP("PCGuvnah")
    book = Reservations()

    @app.tool()
    def capacity_snapshot() -> dict:
        """Read aggregate capacity, with no process names or filesystem data."""
        with book.lock:
            state = snapshot(interval=0.2)
            book.purge()
            return {**state, "slots": book.policy.slots, "leases": len(book.active)}

    @app.tool()
    def request_resources(
        threads: int,
        ram_mib: int,
        vram_mib: int = 0,
        seconds: int = 60,
        foreground: bool = False,
    ) -> dict:
        """Reserve for up to five minutes. Only mark work prioritized by the user as foreground. Base capacity checks always apply."""
        return book.request(threads, ram_mib, vram_mib, seconds, foreground)

    @app.tool()
    def release_resources(lease: str) -> bool:
        """Release a reservation in this server."""
        return book.release(lease)

    app.run(transport="stdio")


if __name__ == "__main__":
    serve()
