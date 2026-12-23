import sys

import atheris

with atheris.instrument_imports():
    import chess
    import chess.variant


def fuzz(buf: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(buf)
    cls = fdp.PickValueInList(chess.variant.VARIANTS)
    board = cls(chess960=fdp.ConsumeBool())
    if fdp.ConsumeBool():
        board.set_chess960_pos(fdp.ConsumeIntInRange(0, 959))
    before = board.fen()

    try:
        variation = board.unpack_variation(fdp.ConsumeBytes(fdp.remaining_bytes()))
    except ValueError:
        return

    repacked = board.pack_variation(variation)
    assert board.unpack_variation(repacked) == variation, (board, variation, repacked)
    assert board.fen() == before

    for move in variation:
        assert board.is_legal(move), (board, move)
        board.push(move)


if __name__ == "__main__":
    atheris.Setup(sys.argv, fuzz)
    atheris.Fuzz()
