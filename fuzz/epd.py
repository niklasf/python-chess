import sys

from collections.abc import Mapping

import atheris

with atheris.instrument_imports():
    import chess


Operand = None | str | int | float | chess.Move | list[chess.Move]


def normalize(ops: Mapping[str, Operand]) -> dict[str, Operand]:
    return {k: sorted(v, key=chess.Move.uci) if k in ["am", "bm"] and isinstance(v, list) else v for k, v in ops.items()}


def fuzz(buf: bytes) -> None:
    try:
        epd = buf.decode("utf-8")
    except UnicodeDecodeError:
        return

    try:
        board, ops = chess.Board.from_epd(epd)
    except ValueError:
        return

    sanitized_epd = board.epd(ops)
    sanitized_board, sanitized_ops = chess.Board.from_epd(sanitized_epd)
    assert board == sanitized_board
    assert normalize(ops) == normalize(sanitized_ops), (ops, sanitized_ops)


if __name__ == "__main__":
    atheris.Setup(sys.argv, fuzz)
    atheris.Fuzz()
