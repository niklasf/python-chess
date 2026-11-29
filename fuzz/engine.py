import asyncio
import logging
import sys

from typing import Self

import atheris

with atheris.instrument_imports():
    import chess.engine


logging.getLogger("chess.engine").setLevel(logging.CRITICAL)


def fuzz(buf: bytes) -> None:
    lines = buf.split(b"!")

    class FuzzTransport(asyncio.BaseTransport):
        def __init__(self, protocol: chess.engine.UciProtocol) -> None:
            self.protocol = protocol
            self.protocol.connection_made(self)

        def get_pipe_transport(self, fd: int) -> Self:
            assert fd == 0, f"expected 0 for stdin, got {fd}"
            return self

        def write(self, data: bytes) -> None:
            if lines:
                asyncio.get_running_loop().call_soon(self.protocol.pipe_data_received, 1, lines.pop(0))

        def get_pid(self) -> int:
            return id(self)

        def get_returncode(self) -> int:
            return 0

    async def main() -> None:
        protocol = chess.engine.UciProtocol()
        FuzzTransport(protocol)
        await asyncio.wait_for(protocol.initialize(), 0.1)
        await asyncio.wait_for(protocol.ping(), 0.1)
        await asyncio.wait_for(protocol.analysis(chess.Board(), chess.engine.Limit(nodes=1)), 0.1)

    try:
        asyncio.run(main())
    except asyncio.TimeoutError:
        pass
    except UnicodeDecodeError:
        pass
    except chess.engine.EngineError:
        pass


if __name__ == "__main__":
    atheris.Setup(sys.argv, fuzz)
    atheris.Fuzz()
