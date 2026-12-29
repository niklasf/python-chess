import textwrap
import unittest
import io

import chess
import chess.pgn
import chess.syzygy
import chess.variant


class AntichessTestCase(unittest.TestCase):
    def test_pack(self):
        board = chess.variant.AntichessBoard()
        self.assertEqual(board.pack().hex(), "ffff00000000ffff26844a62000000001111111137955b73000006")
        self.assertEqual(chess.variant.from_packed(board.pack()), board)

        # Lichess compatible encoding without promoted kings.
        board = chess.variant.AntichessBoard("6k1/8/8/8/8/8/1K~6/R3K2R w KQ - 0 1")
        self.assertEqual(board.status(), chess.STATUS_INVALID_CASTLING_RIGHTS)
        with self.assertRaises(ValueError):
            board.pack()
        board.castling_rights = chess.BB_EMPTY
        self.assertEqual(chess.variant.from_packed(board.pack()), board)

    def test_empty_side(self):
        # The side that just lost all pieces must be to move.
        self.assertEqual(chess.variant.AntichessBoard("8/8/8/8/8/8/8/K7 w - - 0 1").status(), chess.STATUS_VARIANT)
        self.assertEqual(chess.variant.AntichessBoard("1b6/8/8/8/8/8/8/8 b - - 0 1").status(), chess.STATUS_VARIANT)

        board = chess.variant.AntichessBoard("8/8/8/8/8/8/8/k7 w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)
        self.assertTrue(board.is_variant_end())
        self.assertEqual(board.outcome(), chess.Outcome(chess.Termination.VARIANT_WIN, chess.WHITE))

    def test_status(self):
        # No castling in antichess.
        board = chess.variant.AntichessBoard("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
        self.assertEqual(board.status(), chess.STATUS_INVALID_CASTLING_RIGHTS)

        # Every king beyond the first must have been promoted from a pawn.
        board = chess.variant.AntichessBoard("4k3/8/8/8/8/K7/PPPPPPPP/RNBKKBNR w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_TOO_MUCH_MATERIAL)
        board = chess.variant.AntichessBoard("4k3/8/8/8/8/8/8/KKKKKKKK w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)

        # Checks do not matter.
        board = chess.variant.AntichessBoard("8/8/8/8/8/1n1n4/8/2K5 w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)


class SuicideTestCase(unittest.TestCase):
    def test_chess960_pos_without_castling(self):
        board = chess.variant.AntichessBoard.from_chess960_pos(518)
        self.assertEqual(board.fen(), chess.variant.AntichessBoard.starting_fen)
        self.assertTrue(board.is_valid())

        for scharnagl in range(960):
            board = chess.variant.AntichessBoard.from_chess960_pos(scharnagl)
            self.assertEqual(board.castling_rights, chess.BB_EMPTY)
            self.assertEqual(board.chess960_pos(), scharnagl)

        board.castling_rights = board.rooks
        self.assertIs(board.chess960_pos(), None)
        self.assertEqual(board.chess960_pos(ignore_castling=True), 959)

    def test_pack(self):
        board = chess.variant.SuicideBoard()
        self.assertEqual(board.pack().hex(), "ffff00000000ffff2d844ad200000000111111113e955be3000080")
        self.assertEqual(chess.variant.from_packed(board.pack()), board)

        # Promoted kings are included while there are castling rights.
        board = chess.variant.SuicideBoard("6k1/8/8/8/8/8/1K~6/R3K2R w KQ - 0 1")
        packed = bytes.fromhex("4000000000000291adad0b00008000000000000002")
        self.assertEqual(board.pack(), packed)
        unpacked = chess.variant.from_packed(packed)
        self.assertIs(type(unpacked), chess.variant.SuicideBoard)
        self.assertEqual(unpacked, board)
        self.assertEqual(unpacked.promoted, chess.BB_B2)
        unpacked.push_uci("b2b3")
        self.assertEqual(unpacked.castling_xfen(), "KQ")

        # Promoted kings are irrelevant without castling rights.
        self.assertEqual(chess.variant.SuicideBoard.from_packed(bytes.fromhex("00000000000000800a0000800000000000000080")).promoted, chess.BB_EMPTY)

        # Only kings can be promoted.
        with self.assertRaises(ValueError):
            chess.variant.SuicideBoard.from_packed(bytes.fromhex("0000000000000080020000800000000000000080"))

        # Not interchangeable with Antichess or Giveaway.
        with self.assertRaises(ValueError):
            chess.variant.SuicideBoard.from_packed(b"")
        with self.assertRaises(ValueError):
            chess.variant.SuicideBoard.from_packed(chess.variant.GiveawayBoard().pack())

    def test_status(self):
        # Castling is allowed in suicide chess.
        board = chess.variant.SuicideBoard("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)

    def test_parse_san(self):
        board = chess.variant.SuicideBoard()
        board.push_san("e4")
        board.push_san("d5")

        # Capture is mandatory.
        with self.assertRaises(chess.IllegalMoveError):
            board.push_san("Nf3")

    def test_parse_san_castling(self):
        # Capture is mandatory.
        board = chess.variant.SuicideBoard("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        for san in ["O-O", "O-O-O"]:
            with self.assertRaises(chess.IllegalMoveError):
                board.parse_san(san)

        # No capture available.
        board = chess.variant.SuicideBoard("4k3/8/8/8/8/8/P6P/R3K2R w KQ - 0 1")
        self.assertEqual(board.parse_san("O-O"), chess.Move.from_uci("e1g1"))
        self.assertEqual(board.parse_san("O-O-O"), chess.Move.from_uci("e1c1"))

    def test_is_legal(self):
        board = chess.variant.SuicideBoard("4k3/8/8/8/8/1r3B2/8/4K3 b - - 0 1")
        Rxf3 = board.parse_san("Rxf3")
        Rb4 = chess.Move.from_uci("b3b4")
        self.assertTrue(board.is_legal(Rxf3))
        self.assertIn(Rxf3, board.generate_legal_moves())
        self.assertFalse(board.is_legal(Rb4))
        self.assertNotIn(Rb4, board.generate_legal_moves())

    def test_suicide_insufficient_material(self):
        # Kings only.
        board = chess.variant.SuicideBoard("8/8/8/2k5/8/8/4K3/8 b - - 0 1")
        self.assertFalse(board.is_insufficient_material())

        # Bishops on the same color.
        board = chess.variant.SuicideBoard("8/8/8/5b2/2B5/1B6/8/8 b - - 0 1")
        self.assertFalse(board.is_insufficient_material())

        # Opposite-color bishops.
        board = chess.variant.SuicideBoard("4b3/8/8/8/3B4/2B5/8/8 b - - 0 1")
        self.assertTrue(board.is_insufficient_material())

        # Pawn not blocked.
        board = chess.variant.SuicideBoard("8/5b2/5P2/8/3B4/2B5/8/8 b - - 0 1")
        self.assertFalse(board.is_insufficient_material())

        # Pawns blocked, but on wrong color.
        board = chess.variant.SuicideBoard("8/5p2/5P2/8/8/8/3b4/8 b - - 0 1")
        self.assertFalse(board.is_insufficient_material())

        # Stalemate.
        board = chess.variant.SuicideBoard("6B1/6pB/6P1/8/8/8/8/8 b - - 0 1")
        self.assertFalse(board.is_insufficient_material())

        # Pawns not really locked up.
        board = chess.variant.SuicideBoard("8/8/8/2pp4/2PP4/8/8/8 w - - 0 1")
        self.assertFalse(board.is_insufficient_material())

    def test_king_promotions(self):
        board = chess.variant.SuicideBoard("8/6P1/8/3K1k2/8/8/3p4/8 b - - 0 1")
        d1K = chess.Move.from_uci("d2d1k")
        self.assertIn(d1K, board.generate_legal_moves())
        self.assertTrue(board.is_pseudo_legal(d1K))
        self.assertTrue(board.is_legal(d1K))
        self.assertEqual(board.san(d1K), "d1=K")
        self.assertEqual(board.parse_san("d1=K"), d1K)

    def test_promoted_king_move_preserves_castling_rights(self):
        board = chess.variant.SuicideBoard("6k1/8/8/8/8/8/1K~6/R3K2R w KQ - 0 1")
        move = chess.Move.from_uci("b2b3")
        self.assertTrue(board.is_valid())
        self.assertIn(move, board.legal_moves)

        board.push(move)

        self.assertEqual(board.castling_xfen(), "KQ")


class AtomicTestCase(unittest.TestCase):
    def test_status(self):
        # Opposite check.
        board = chess.variant.AtomicBoard("k7/8/8/8/8/8/8/R3K3 w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_OPPOSITE_CHECK)

        # Connected kings are not in check.
        board = chess.variant.AtomicBoard("8/8/8/8/8/8/1k6/R1K5 w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)

        # Side to move already lost its king.
        board = chess.variant.AtomicBoard("4k3/8/8/8/8/8/8/R7 w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)
        board = chess.variant.AtomicBoard("4k3/8/8/8/8/8/8/R7 b - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_MISSING_KING)

        # Pieces can not give check without their own king.
        board = chess.variant.AtomicBoard("8/8/8/8/8/8/8/r3K3 b - - 0 1")
        self.assertFalse(board.was_into_check())
        self.assertEqual(board.status(), chess.STATUS_VALID)
        board = chess.variant.AtomicBoard("8/8/8/8/8/8/8/r3K3 w - - 0 1")
        self.assertFalse(board.is_check())

    def test_atomic_capture(self):
        fen = "rnbqkb1r/pp2pppp/2p2n2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq - 3 4"
        board = chess.variant.AtomicBoard(fen)
        board.push_san("dxc4")
        self.assertEqual(board.fen(), "rnbqkb1r/pp2pppp/2p2n2/8/3P4/5N2/PP2PPPP/R1BQKB1R w KQkq - 0 5")
        board.pop()
        self.assertEqual(board.fen(), fen)

    def test_atomic_mate_legality(self):
        # We are in check. Not just any move will do.
        board = chess.variant.AtomicBoard("8/8/1Q2pk2/8/8/8/3K4/1n6 w - - 0 1")
        self.assertTrue(board.is_check())
        Qa7 = chess.Move.from_uci("b6a7")
        self.assertTrue(board.is_pseudo_legal(Qa7))
        self.assertFalse(board.is_legal(Qa7))
        self.assertNotIn(Qa7, board.generate_legal_moves())

        # Ignore check to explode the opponent's king.
        Qxe6 = board.parse_san("Qxe6#")
        self.assertTrue(board.is_legal(Qxe6))
        self.assertIn(Qxe6, board.generate_legal_moves())

        # Exploding both kings is not a legal check evasion.
        board = chess.variant.AtomicBoard("8/8/8/2K5/2P5/2k1n3/8/2R5 b - - 0 1")
        Nxc4 = chess.Move.from_uci("e3c4")
        self.assertTrue(board.is_pseudo_legal(Nxc4))
        self.assertFalse(board.is_legal(Nxc4))
        self.assertNotIn(Nxc4, board.generate_legal_moves())

    def test_atomic_en_passant(self):
        # Real-world position.
        board = chess.variant.AtomicBoard("rn2kb1r/2p1p2p/p2q1pp1/1pPP4/Q7/4P3/PP3P1P/R3K3 w Qkq b6 0 11")
        board.push_san("cxb6+")
        self.assertEqual(board.fen(), "rn2kb1r/2p1p2p/p2q1pp1/3P4/Q7/4P3/PP3P1P/R3K3 b Qkq - 0 11")

        # Exploding the opponent's king makes en passant legal even though
        # the capturing king would otherwise remain in check.
        board = chess.variant.AtomicBoard("rn3b2/8/p7/1kp5/3p2P1/P2K1P2/2P5/2R2B2 w - - 0 1")
        board.push_uci("c2c4")
        move = chess.Move.from_uci("d4c3")
        self.assertTrue(board.is_legal(move))
        self.assertIn(move, board.generate_legal_moves())
        self.assertIn(move, board.generate_legal_ep())
        self.assertIn(move, board.generate_legal_captures())
        self.assertTrue(board.has_legal_en_passant())
        self.assertEqual(board.fen().split()[3], "c3")
        self.assertEqual(board.epd().split()[3], "c3")

        # Exploding the capturing king makes en passant illegal, even if the
        # usual check test considers the king safe after the explosion.
        board = chess.variant.AtomicBoard("8/R7/8/6P1/2p1kP2/2K4N/3P4/8 w - - 0 1")
        board.push_uci("d2d4")
        move = chess.Move.from_uci("c4d3")
        self.assertFalse(board.is_legal(move))
        self.assertNotIn(move, board.generate_legal_moves())
        self.assertNotIn(move, board.generate_legal_ep())
        self.assertNotIn(move, board.generate_legal_captures())
        self.assertFalse(board.has_legal_en_passant())
        self.assertEqual(board.fen().split()[3], "-")
        self.assertEqual(board.epd().split()[3], "-")

        # Test the explosion radius.
        board = chess.variant.AtomicBoard("3kK3/8/8/2NNNNN1/2NN1pN1/2NN1NN1/2NNPNN1/2NNNNN1 w - - 0 1")
        board.push_san("e4")
        board.push_san("fxe3")
        self.assertEqual(board.fen(), "3kK3/8/8/2NNNNN1/2N3N1/2N3N1/2N3N1/2NNNNN1 w - - 0 2")

    def test_atomic_insufficient_material(self):
        # Starting position.
        board = chess.variant.AtomicBoard()
        self.assertFalse(board.is_insufficient_material())

        # Single rook.
        board = chess.variant.AtomicBoard("8/3k4/8/8/4R3/4K3/8/8 w - - 0 1")
        self.assertTrue(board.is_insufficient_material())

        # Only bishops, but no captures possible.
        board = chess.variant.AtomicBoard("7k/4b3/8/8/8/3B4/2B5/K7 w - - 0 1")
        self.assertTrue(board.is_insufficient_material())

        # Bishops of both sides on the same color complex.
        board = chess.variant.AtomicBoard("7k/3b4/8/8/8/3B4/2B5/K7 w - - 0 1")
        self.assertFalse(board.is_insufficient_material())

        # Knights on both sides.
        board = chess.variant.AtomicBoard("8/1n6/1k6/8/8/8/3KN3/8 w - - 0 1")
        self.assertFalse(board.is_insufficient_material())

        # Two knights can not win.
        board = chess.variant.AtomicBoard("8/1nn5/1k6/8/8/8/3K4/8 w - - 0 1")
        self.assertTrue(board.is_insufficient_material())

        # KQN can win (even KQ could).
        board = chess.variant.AtomicBoard("3Q4/5kKB/8/8/8/8/8/8 b - - 0 1")
        self.assertFalse(board.is_insufficient_material())

    def test_castling_uncovered_rank_attack(self):
        board = chess.variant.AtomicBoard("8/8/8/8/8/8/4k3/rR4KR w KQ - 0 1", chess960=True)
        self.assertFalse(board.is_legal(chess.Move.from_uci("g1b1")))

        # Kings are touching at the end.
        board = chess.variant.AtomicBoard("8/8/8/8/8/8/2k5/rR4KR w KQ - 0 1", chess960=True)
        self.assertTrue(board.is_legal(chess.Move.from_uci("g1b1")))

    def test_atomic_castle_with_kings_touching(self):
        board = chess.variant.AtomicBoard("5b1r/1p5p/4ppp1/4Bn2/1PPP1PP1/4P2P/3k4/4K2R w K - 1 1")
        board.push_san("O-O")
        self.assertEqual(board.fen(), "5b1r/1p5p/4ppp1/4Bn2/1PPP1PP1/4P2P/3k4/5RK1 b - - 2 1")

        board = chess.variant.AtomicBoard("8/8/8/8/8/8/4k3/R3K2q w Q - 0 1")
        board.push_san("O-O-O")
        self.assertEqual(board.fen(), "8/8/8/8/8/8/4k3/2KR3q b - - 1 1")

        board = chess.variant.AtomicBoard("8/8/8/8/8/8/5k2/R3K2r w Q - 0 1")
        with self.assertRaises(chess.IllegalMoveError):
            board.push_san("O-O-O")

        board = chess.variant.AtomicBoard("8/8/8/8/8/8/6k1/R5Kr w Q - 0 1", chess960=True)
        with self.assertRaises(chess.IllegalMoveError):
            board.push_san("O-O-O")

        board = chess.variant.AtomicBoard("8/8/8/8/8/8/4k3/r2RK2r w D - 0 1", chess960=True)
        with self.assertRaises(chess.IllegalMoveError):
            board.push_san("O-O-O")

    def test_castling_rights_explode_with_king(self):
        board = chess.variant.AtomicBoard("rnb1kbnr/pppppppp/8/4q3/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1")
        board.push_san("Qxe2#")
        self.assertEqual(board.fen(), "rnb1kbnr/pppppppp/8/8/8/8/PPPP1PPP/RNB3NR w kq - 0 2")
        self.assertEqual(board.castling_rights, chess.BB_A8 | chess.BB_H8)

    def test_lone_king_wdl(self):
        tables = chess.syzygy.Tablebase(VariantBoard=chess.variant.AtomicBoard)
        board = chess.variant.AtomicBoard.empty()
        board.set_piece_at(chess.D1, chess.Piece.from_symbol("k"))
        self.assertEqual(tables.probe_wdl(board), -2)

    def test_atomic_validity(self):
        # 14 checkers, the maximum in Atomic chess.
        board = chess.variant.AtomicBoard("3N1NB1/2N1Q1N1/3RkR2/2NP1PN1/3NKN2/8/8/n7 b - - 0 1")
        self.assertEqual(chess.popcount(board.checkers_mask()), 14)
        self.assertEqual(board.status(), chess.STATUS_VALID)

        # Multiple stepping checkers possible, because opponent king may have
        # moved away.
        board = chess.variant.AtomicBoard("8/8/N7/2k1K3/N7/8/8/8 b - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)

    def test_atomic960(self):
        pgn = io.StringIO(
            textwrap.dedent("""\
            [Variant "Atomic"]
            [FEN "rkrbbnnq/pppppppp/8/8/8/8/PPPPPPPP/RKRBBNNQ w KQkq - 0 1"]

            1. g3 d5 2. Nf3 e5 3. Ng5 Bxg5 4. Qf3 Ne6 5. Qa3 a5 6. d4 g6 7. c3 h5 8. h4 Qh6 9. Bd2 Qxd2 10. O-O-O *
            """)
        )
        game = chess.pgn.read_game(pgn)
        self.assertTrue(game.board().chess960)
        self.assertEqual(game.end().parent.board().fen(), "rkr1b1n1/1pp2p2/4n1p1/p2pp2p/3P3P/Q1P3P1/PP2PP2/RK3N2 w Qkq - 0 10")
        self.assertEqual(game.end().board().fen(), "rkr1b1n1/1pp2p2/4n1p1/p2pp2p/3P3P/Q1P3P1/PP2PP2/2KR1N2 b kq - 1 10")

    def test_atomic_king_exploded(self):
        board = chess.variant.AtomicBoard("rn5r/pp4pp/2p3Nn/5p2/1b2P1PP/8/PPP2P2/R1B1KB1R b KQ - 0 9")
        self.assertEqual(board.outcome().winner, chess.WHITE)
        self.assertEqual(board.status(), chess.STATUS_VALID)


class RacingKingsTestCase(unittest.TestCase):
    def test_variant_end(self):
        board = chess.variant.RacingKingsBoard()
        board.push_san("Nxc2")
        self.assertFalse(board.is_variant_draw())
        self.assertFalse(board.is_variant_loss())
        self.assertFalse(board.is_variant_win())

        # Black is given a chance to catch up.
        board = chess.variant.RacingKingsBoard("1K6/7k/8/8/8/8/8/8 b - - 0 1")
        self.assertFalse(board.is_game_over())

        board.push_san("Kg7")  # ??
        self.assertFalse(board.is_variant_draw())
        self.assertTrue(board.is_variant_win())
        self.assertFalse(board.is_variant_loss())

        # White to move is lost, because black reached the backrank.
        board = chess.variant.RacingKingsBoard("1k6/6K1/8/8/8/8/8/8 w - - 0 1")
        self.assertFalse(board.is_variant_draw())
        self.assertFalse(board.is_variant_win())
        self.assertTrue(board.is_variant_loss())

        # Black to move is lost, because they cannot reach the backrank.
        board = chess.variant.RacingKingsBoard("5RK1/1k6/8/8/8/8/8/8 b - - 0 1")
        self.assertFalse(board.is_variant_draw())
        self.assertFalse(board.is_variant_win())
        self.assertTrue(board.is_variant_loss())

        # White far away.
        board = chess.variant.RacingKingsBoard("k1q1R2Q/3N4/8/8/5K2/6n1/1b6/1r6 w - - 4 19")
        self.assertTrue(board.is_variant_end())
        self.assertTrue(board.is_variant_loss())
        self.assertFalse(board.is_variant_win())
        self.assertFalse(board.is_variant_draw())
        self.assertEqual(board.result(), "0-1")

        # Black near backrank, but cannot move there.
        board = chess.variant.RacingKingsBoard("2KR4/k7/2Q5/4q3/8/8/8/2N5 b - - 0 1")
        self.assertTrue(board.is_variant_end())
        self.assertTrue(board.is_variant_loss())
        self.assertFalse(board.is_variant_win())
        self.assertFalse(board.is_variant_draw())
        self.assertEqual(board.result(), "1-0")

        # Black two moves away.
        board = chess.variant.RacingKingsBoard("1r4RK/6R1/k1r5/8/8/8/4N3/q2n1n2 b - - 0 1")
        self.assertTrue(board.is_variant_end())
        self.assertTrue(board.is_variant_loss())
        self.assertFalse(board.is_variant_win())
        self.assertFalse(board.is_variant_draw())
        self.assertEqual(board.result(), "1-0")

        # Both sides already reached the backrank.
        board = chess.variant.RacingKingsBoard("kr3NK1/1q2R3/8/8/8/5n2/2N5/1rb2B1R w - - 11 14")
        self.assertTrue(board.is_variant_end())
        self.assertFalse(board.is_variant_loss())
        self.assertFalse(board.is_variant_win())
        self.assertTrue(board.is_variant_draw())
        self.assertEqual(board.result(), "1/2-1/2")

        # Another draw.
        board = chess.variant.RacingKingsBoard("1knq1RK1/2n5/8/8/3N4/6N1/6B1/8 w - - 23 25")
        self.assertTrue(board.is_variant_end())
        self.assertFalse(board.is_variant_loss())
        self.assertFalse(board.is_variant_win())
        self.assertTrue(board.is_variant_draw())
        self.assertEqual(board.result(), "1/2-1/2")

    def test_stalemate(self):
        board = chess.variant.RacingKingsBoard("1Q4R1/5K2/4B3/8/8/3N4/8/k7 b - - 0 1")
        self.assertTrue(board.is_game_over())
        self.assertTrue(board.is_stalemate())
        self.assertFalse(board.is_variant_win())
        self.assertFalse(board.is_variant_draw())
        self.assertFalse(board.is_variant_loss())
        self.assertEqual(board.result(), "1/2-1/2")

        # Here white already reached the backrank.
        board = chess.variant.RacingKingsBoard("4Q1K1/8/7k/4R3/8/5B2/8/3N4 b - - 0 1")
        self.assertTrue(board.is_game_over())
        self.assertFalse(board.is_stalemate())
        self.assertFalse(board.is_variant_win())
        self.assertTrue(board.is_variant_loss())
        self.assertFalse(board.is_variant_draw())
        self.assertEqual(board.result(), "1-0")

    def test_race_over(self):
        self.assertTrue(chess.variant.RacingKingsBoard().is_valid())

        # This position with black to move and both kings on the backrank is
        # invalid because the race should have been over already.
        board = chess.variant.RacingKingsBoard("3krQK1/8/8/8/1q6/3B1N2/1b6/1R4R1 b - - 0 0")
        self.assertEqual(board.status(), chess.STATUS_VARIANT)

    def test_race_material(self):
        board = chess.variant.RacingKingsBoard()

        # Switch color of the black rook.
        board.set_piece_at(chess.B1, chess.Piece.from_symbol("R"))
        self.assertEqual(board.status(), chess.STATUS_TOO_MUCH_MATERIAL)

    def test_legal_moves_after_end(self):
        board = chess.variant.RacingKingsBoard("1k5b/5b2/8/8/8/8/3N3K/N4B2 w - - 0 1")
        self.assertTrue(board.is_variant_end())
        self.assertTrue(board.is_variant_loss())
        self.assertFalse(board.is_stalemate())
        self.assertFalse(any(board.generate_legal_moves()))

    def test_racing_kings_status_with_check(self):
        board = chess.variant.RacingKingsBoard("8/8/8/8/R7/8/krbnNB1K/qrbnNBRQ b - - 1 1")
        self.assertFalse(board.is_valid())
        self.assertEqual(board.status(), chess.STATUS_IMPOSSIBLE_CHECK)


class HordeTestCase(unittest.TestCase):
    def test_pack(self):
        board = chess.variant.HordeBoard()
        packed = bytes.fromhex("ffff0066ffffffff000000000000000000000000000000000000111111113e955be3000008")
        self.assertEqual(board.pack(), packed)
        self.assertEqual(chess.variant.HordeBoard.from_packed(packed), board)

    def test_status(self):
        board = chess.variant.HordeBoard()
        self.assertEqual(board.status(), chess.STATUS_VALID)

        # Black (non-horde) piece on first rank.
        board = chess.variant.HordeBoard("rnb1kbnr/ppp1pppp/2Pp2PP/1P3PPP/PPP1PPPP/PPP1PPPP/PPP1PPP1/PPPqPP2 w kq - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)

        # Black horde.
        board = chess.variant.HordeBoard().mirror()
        self.assertEqual(board.status(), chess.STATUS_VALID)

        # Exactly one king.
        board = chess.variant.HordeBoard("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_TOO_MANY_KINGS)
        board = chess.variant.HordeBoard("8/8/8/8/8/8/8/PPPPPPPP b - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_MISSING_KING)

        # Horde pawns can not be on the promotion rank.
        board = chess.variant.HordeBoard("1P2k3/8/8/8/8/8/8/PPPPPPPP b - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_PAWNS_ON_BACKRANK)

        # Too many horde pieces.
        board = chess.variant.HordeBoard("4k3/8/PPPPPPPP/PPPPPPPP/PPPPPPPP/PPPPPPPP/PPPPPPPP/8 b - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_TOO_MUCH_MATERIAL)

    def test_double_pawn_push(self):
        board = chess.variant.HordeBoard("8/8/8/8/8/3k1p2/8/PPPPPPPP w - - 0 1")

        # Double pawn push blocked by king.
        self.assertNotIn(chess.Move.from_uci("d1d3"), board.generate_legal_moves())

        # Double pawn push from backrank possible.
        self.assertIn(chess.Move.from_uci("e1e2"), board.generate_legal_moves())
        self.assertTrue(board.is_legal(board.parse_san("e2")))
        self.assertIn(chess.Move.from_uci("e1e3"), board.generate_legal_moves())
        self.assertTrue(board.is_legal(board.parse_san("e3")))

        # En passant not possible.
        board.push_san("e3")
        self.assertFalse(any(board.generate_pseudo_legal_ep()))


class ThreeCheckTestCase(unittest.TestCase):
    def test_pack(self):
        board = chess.variant.ThreeCheckBoard("3r1r2/ppp2pk1/6R1/5R2/2P1p3/8/P1P3PP/7K b - - 0 27 +2+0")
        packed = bytes.fromhex("286740201400c5800a0000611611f17700350520")
        self.assertEqual(board.pack(), packed)
        self.assertEqual(chess.variant.ThreeCheckBoard.from_packed(packed), board)

        with self.assertRaises(ValueError):
            chess.variant.ThreeCheckBoard.from_packed(bytes.fromhex("0000000000000000000005f4"))

    def test_status(self):
        board = chess.variant.ThreeCheckBoard("4k3/8/8/8/8/8/8/4K3 w - - 0+1 1 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)
        board = chess.variant.ThreeCheckBoard("4k3/8/8/8/8/8/8/4K3 w - - 0+0 1 1")
        self.assertEqual(board.status(), chess.STATUS_VARIANT)
        board = chess.variant.ThreeCheckBoard("4k3/8/8/8/8/8/8/4K3 w - - 3+4 1 1")
        self.assertEqual(board.status(), chess.STATUS_VARIANT)

    def test_get_fen(self):
        board = chess.variant.ThreeCheckBoard()
        self.assertEqual(board.fen(), chess.variant.ThreeCheckBoard.starting_fen)
        self.assertEqual(board.epd(), "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 3+3")

        board.push_san("e4")
        board.push_san("e5")
        board.push_san("Qf3")
        board.push_san("Nc6")
        board.push_san("Qxf7+")
        self.assertEqual(board.fen(), "r1bqkbnr/pppp1Qpp/2n5/4p3/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 2+3 0 3")

        lichess_fen = "r1bqkbnr/pppp1Qpp/2n5/4p3/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 0 3 +1+0"
        self.assertEqual(board.fen(), chess.variant.ThreeCheckBoard(lichess_fen).fen())

    def test_copy(self):
        fen = "8/8/1K2p3/3qP2k/8/8/8/8 b - - 2+1 3 57"
        board = chess.variant.ThreeCheckBoard(fen)
        self.assertEqual(board.copy().fen(), fen)

    def test_mirror_checks(self):
        fen = "3R4/1p3rpk/p4p1p/2B1n3/8/2P1PP2/bPN4P/6K1 w - - 5 29 +2+0"
        board = chess.variant.ThreeCheckBoard(fen)
        mirrored = board.mirror()
        self.assertEqual(board, mirrored.mirror())
        white, black = board.remaining_checks[chess.WHITE], board.remaining_checks[chess.BLACK]
        board.apply_mirror()
        self.assertEqual(board, mirrored)
        self.assertEqual(board.remaining_checks[chess.WHITE], black)
        self.assertEqual(board.remaining_checks[chess.BLACK], white)

    def test_set_chess960_pos(self):
        board = chess.variant.ThreeCheckBoard("8/8/1K2p3/3qP2k/8/8/8/8 b - - 2+1 3 57")
        board.set_chess960_pos(518)
        self.assertEqual(board.fen(), chess.variant.ThreeCheckBoard.starting_fen)

    def test_lichess_fen(self):
        board = chess.variant.ThreeCheckBoard("8/8/1K2p3/3qP2k/8/8/8/8 b - - 3 57 +1+2")
        self.assertEqual(board.remaining_checks[chess.WHITE], 2)
        self.assertEqual(board.remaining_checks[chess.BLACK], 1)

    def test_set_epd(self):
        epd = '4r3/ppk3p1/4b2p/2ppPp2/5P2/2P3P1/PP1N2P1/3R2K1 w - - 1+3 foo "bar";'
        board, extra = chess.variant.ThreeCheckBoard.from_epd(epd)
        self.assertEqual(board.epd(), "4r3/ppk3p1/4b2p/2ppPp2/5P2/2P3P1/PP1N2P1/3R2K1 w - - 1+3")
        self.assertEqual(extra["foo"], "bar")

    def test_check_is_irreversible(self):
        board = chess.variant.ThreeCheckBoard()

        move = board.parse_san("Nf3")
        self.assertFalse(board.is_irreversible(move))
        board.push(move)

        move = board.parse_san("e5")
        self.assertTrue(board.is_irreversible(move))
        board.push(move)

        move = board.parse_san("Nxe5")
        self.assertTrue(board.is_irreversible(move))
        board.push(move)

        # Lose castling rights.
        move = board.parse_san("Ke7")
        self.assertTrue(board.is_irreversible(move))
        board.push(move)

        # Give check.
        move = board.parse_san("Nc6+")
        self.assertTrue(board.is_irreversible(move))

    def test_three_check_eq(self):
        a = chess.variant.ThreeCheckBoard()
        a.push_san("e4")

        b = chess.variant.ThreeCheckBoard("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1 +0+0")
        c = chess.variant.ThreeCheckBoard("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1 +0+1")

        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertNotEqual(b, c)

    def test_three_check_root(self):
        board = chess.variant.ThreeCheckBoard("r1bq1bnr/pppp1kpp/2n5/4p3/4P3/8/PPPP1PPP/RNBQK1NR w KQ - 2+3 0 4")
        self.assertEqual(board.root().remaining_checks[chess.WHITE], 2)
        self.assertEqual(board.root().remaining_checks[chess.BLACK], 3)
        self.assertEqual(board.copy().root().remaining_checks[chess.WHITE], 2)
        self.assertEqual(board.copy().root().remaining_checks[chess.BLACK], 3)

        board.push_san("Qf3+")
        board.push_san("Ke6")
        board.push_san("Qb3+")
        self.assertEqual(board.root().remaining_checks[chess.WHITE], 2)
        self.assertEqual(board.root().remaining_checks[chess.BLACK], 3)
        self.assertEqual(board.copy().root().remaining_checks[chess.WHITE], 2)
        self.assertEqual(board.copy().root().remaining_checks[chess.BLACK], 3)

    def test_three_check_epd(self):
        board, ops = chess.variant.ThreeCheckBoard.from_epd("rnb1kbnr/pppp1ppp/8/8/2B1Pp1q/8/PPPP2PP/RNBQ1KNR b kq - 3+2 hmvc 3; fmvn 4; bm Qf2+")
        self.assertEqual(board.remaining_checks[chess.WHITE], 3)
        self.assertEqual(board.remaining_checks[chess.BLACK], 2)
        self.assertEqual(board.halfmove_clock, 3)
        self.assertEqual(board.fullmove_number, 4)
        self.assertEqual(ops["bm"], [chess.Move.from_uci("h4f2")])
        self.assertEqual(board.epd(ops), "rnb1kbnr/pppp1ppp/8/8/2B1Pp1q/8/PPPP2PP/RNBQ1KNR b kq - 3+2 hmvc 3; fmvn 4; bm Qf2+;")

    def test_epd_chess960_castling(self):
        fen = "brqkrbnn/pp2pp2/3p2p1/2p2Q1p/3P4/8/PPP1PPPP/BR1KRBNN w KQkq - 3+3"
        board = chess.variant.ThreeCheckBoard(f"{fen} 0 1", chess960=True)
        move = board.parse_san("O-O-O")

        epd = board.epd({"bm": [move]})
        self.assertEqual(epd, f"{fen} bm O-O-O;")

        parsed, ops = chess.variant.ThreeCheckBoard.from_epd(epd, chess960=True)
        self.assertEqual(parsed, board)
        self.assertEqual(ops["bm"], [move])


class CrazyhouseTestCase(unittest.TestCase):
    def test_pawn_drop_zeroes_halfmove_clock(self):
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/4K3[NP] w - - 5 20")
        board.push_san("N@c3")
        self.assertEqual(board.halfmove_clock, 6)
        board.pop()
        board.push_san("P@e4")
        self.assertEqual(board.halfmove_clock, 0)
        self.assertEqual(board.pop(), chess.Move.from_uci("P@e4"))
        self.assertEqual(board.halfmove_clock, 5)

    def test_no_fifty_move_rule(self):
        board = chess.variant.CrazyhouseBoard("r3k2r/8/8/8/8/8/8/R3K2R[] w KQkq - 98 80")
        for san in ["Ra2", "Ra7", "Rb2"]:
            board.push_san(san)
            self.assertFalse(board.is_fifty_moves())
            self.assertFalse(board.can_claim_fifty_moves())
            self.assertFalse(board.can_claim_draw())
            self.assertIs(board.outcome(claim_draw=True), None)
        self.assertEqual(board.halfmove_clock, 101)

    def test_epd(self):
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/4K3[Qn] w - - 0 1")
        self.assertEqual(board.epd({"bm": [chess.Move.from_uci("Q@e7")], "id": "x"}), '4k3/8/8/8/8/8/8/4K3[Qn] w - - bm Q@e7+; id "x";')
        board2, ops = chess.variant.CrazyhouseBoard.from_epd(board.epd({"bm": [chess.Move.from_uci("Q@e7")], "id": "x"}))
        self.assertEqual(board2, board)
        self.assertEqual(ops, {"bm": [chess.Move.from_uci("Q@e7")], "id": "x"})

    def test_pack(self):
        board = chess.variant.CrazyhouseBoard("r2N~4/pkpp1pRp/1p2pN2/4P3/8/2B1Bp2/PPP1qP1q/R1K5/NBRppnnb b - - 0 26")
        packed = bytes.fromhex("09ef32100034b705a6009090440111121f111627003301202111010008")
        self.assertEqual(board.pack(), packed)
        board2 = chess.variant.CrazyhouseBoard.from_packed(packed)
        self.assertEqual(board2, board)
        self.assertEqual(board2.promoted, chess.BB_D8)

        board = chess.variant.CrazyhouseBoard()
        self.assertEqual(chess.variant.CrazyhouseBoard.from_packed(board.pack()), board)

        board.pockets[chess.WHITE].add(chess.KING)
        with self.assertRaises(ValueError):
            board.pack()

        with self.assertRaises(ValueError):
            chess.variant.CrazyhouseBoard.from_packed(bytes.fromhex("000000000000000000000100000000000000000000000001"))  # Promoted on empty square
        with self.assertRaises(ValueError):
            chess.variant.CrazyhouseBoard.from_packed(chess.Board().pack())

    def test_status(self):
        board = chess.variant.CrazyhouseBoard()
        self.assertEqual(board.status(), chess.STATUS_VALID)

        # Too many pieces of a type, counting pockets.
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/4K3[QQQ] w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_TOO_MUCH_MATERIAL)

        # Promoted pieces count as pawns.
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/Q~Q~Q~1K3[Q] w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_VALID)
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/PPPPPPPP/Q~Q~Q~1K3[pppppppp] w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_TOO_MUCH_MATERIAL)

        # No kings in pockets.
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/4K3[K] w - - 0 1")
        self.assertEqual(board.status(), chess.STATUS_TOO_MANY_KINGS)

    def test_drop_is_into_check(self):
        # Not in check.
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/4K3[N] w - - 0 1")
        self.assertFalse(board.is_into_check(chess.Move.from_uci("N@d4")))

        # Drops between the king and the checking rook block the check.
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/r3K3[N] w - - 0 1")
        self.assertFalse(board.is_into_check(chess.Move.from_uci("N@c1")))
        self.assertTrue(board.is_into_check(chess.Move.from_uci("N@d4")))
        self.assertFalse(board.is_into_check(chess.Move.from_uci("e1d2")))
        self.assertTrue(board.is_into_check(chess.Move.from_uci("e1d1")))

        # A drop can not block a double check.
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/3n4/8/r3K3[N] w - - 0 1")
        self.assertTrue(board.is_into_check(chess.Move.from_uci("N@c1")))

    def test_xboard_null_move(self):
        board = chess.variant.CrazyhouseBoard()
        self.assertEqual(board.parse_xboard(board.xboard(chess.Move.null())), chess.Move.null())

        game = chess.pgn.read_game(io.StringIO('[Variant "Crazyhouse"]\n\n1. e4 d5 2. exd5 @@@@ 3. @e4 *'))
        self.assertEqual(game.errors, [])
        self.assertEqual([move.uci() for move in game.mainline_moves()], ["e2e4", "d7d5", "e4d5", "0000", "P@e4"])

    def test_pawn_drop(self):
        board = chess.variant.CrazyhouseBoard("r2q1rk1/ppp2pp1/1bnp3p/3B4/3PP1b1/4PN2/PP4PP/R2Q1RK1[BNPnp] b - - 0 13")
        P_at_e6 = chess.Move.from_uci("P@e6")
        self.assertIn(chess.E6, board.legal_drop_squares())
        self.assertIn(P_at_e6, board.generate_legal_moves())
        self.assertTrue(board.is_pseudo_legal(P_at_e6))
        self.assertTrue(board.is_legal(P_at_e6))
        self.assertEqual(board.uci(P_at_e6), "P@e6")
        self.assertEqual(board.san(P_at_e6), "@e6")

    def test_lichess_pgn(self):
        with open("data/pgn/saturs-jannlee-zh-lichess.pgn") as pgn:
            game = chess.pgn.read_game(pgn)
            final_board = game.end().board()
            self.assertEqual(final_board.fen(), "r4r2/ppp2ppk/pb1p1pNp/K2NpP2/3qn3/1B3b2/PP5P/8[QRRBNPP] w - - 2 62")
            self.assertTrue(final_board.is_valid())

        with open("data/pgn/knightvuillaume-jannlee-zh-lichess.pgn") as pgn:
            game = chess.pgn.read_game(pgn)
            self.assertEqual(game.end().board().move_stack[23], chess.Move.from_uci("N@f3"))

    def test_pawns_in_pocket(self):
        board = chess.variant.CrazyhouseBoard("r2q1rk1/ppp2pp1/1bnp3p/3Bp3/4P1b1/2PPPN2/PP4PP/R2Q1RK1/NBn w - - 22 12")
        board.push_san("d4")
        board.push_san("exd4")
        board.push_san("cxd4")
        self.assertEqual(board.fen(), "r2q1rk1/ppp2pp1/1bnp3p/3B4/3PP1b1/4PN2/PP4PP/R2Q1RK1[BNPnp] b - - 0 13")
        board.push_san("@e6")
        self.assertEqual(board.fen(), "r2q1rk1/ppp2pp1/1bnpp2p/3B4/3PP1b1/4PN2/PP4PP/R2Q1RK1[BNPn] w - - 0 14")

    def test_capture(self):
        board = chess.variant.CrazyhouseBoard("4k3/8/8/1n6/8/3B4/8/4K3 w - - 0 1")
        board.push_san("Bxb5+")
        self.assertEqual(board.fen(), "4k3/8/8/1B6/8/8/8/4K3[N] b - - 0 1")
        board.pop()
        self.assertEqual(board.fen(), "4k3/8/8/1n6/8/3B4/8/4K3[] w - - 0 1")

    def test_capture_with_promotion(self):
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/1p6/2R1K3 b - - 0 1")
        move = board.parse_san("bxc1=Q")
        self.assertFalse(board.is_irreversible(move))
        board.push(move)
        self.assertEqual(board.fen(), "4k3/8/8/8/8/8/8/2q~1K3[r] w - - 0 2")
        board.pop()
        self.assertEqual(board.fen(), "4k3/8/8/8/8/8/1p6/2R1K3[] b - - 0 1")

    def test_illegal_drop_uci(self):
        board = chess.variant.CrazyhouseBoard()
        with self.assertRaises(chess.IllegalMoveError):
            board.parse_uci("N@f3")

    def test_crazyhouse_fen(self):
        fen = "r3kb1r/p1pN1ppp/2p1p3/8/2Pn4/3Q4/PP3PPP/R1B2q~K1[] w kq - 0 1"
        board = chess.variant.CrazyhouseBoard(fen)
        self.assertEqual(board.fen(), fen)

    def test_push_pop_ep(self):
        fen = "rnbqkb1r/ppp1pppp/5n2/3pP3/8/8/PPPP1PPP/RNBQKBNR[] w KQkq d6 0 3"
        board = chess.variant.CrazyhouseBoard(fen)
        board.push_san("exd6")
        self.assertEqual(board.fen(), "rnbqkb1r/ppp1pppp/3P1n2/8/8/8/PPPP1PPP/RNBQKBNR[P] b KQkq - 0 3")
        self.assertEqual(board.pop(), chess.Move.from_uci("e5d6"))
        self.assertEqual(board.fen(), fen)

    def test_crazyhouse_insufficient_material(self):
        board = chess.variant.CrazyhouseBoard()
        self.assertFalse(board.is_insufficient_material())

        board = chess.variant.CrazyhouseBoard.empty()
        self.assertTrue(board.is_insufficient_material())

        board.pockets[chess.WHITE].add(chess.PAWN)
        self.assertFalse(board.is_insufficient_material())

    def test_mirror_pockets(self):
        fen = "r1b1k2r/p1pq1ppp/1bBbnp2/8/6N1/5P2/PPP2PPP/R4RK1/PQPPNn w kq - 30 16"
        board = chess.variant.CrazyhouseBoard(fen)
        mirrored = board.mirror()
        self.assertEqual(board, mirrored.mirror())
        white, black = str(board.pockets[chess.WHITE]), str(board.pockets[chess.BLACK])
        board.apply_mirror()
        self.assertEqual(board, mirrored)
        self.assertEqual(str(board.pockets[chess.WHITE]), black)
        self.assertEqual(str(board.pockets[chess.BLACK]), white)

    def test_set_chess960_pos(self):
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/4K3[QNpp] b - - 0 30")
        board.set_chess960_pos(518)
        self.assertEqual(board.fen(), chess.variant.CrazyhouseBoard.starting_fen)

    def test_root_pockets(self):
        board = chess.variant.CrazyhouseBoard("r2B1rk1/ppp2ppp/3p4/4p3/2B5/2NP1R1P/PPPn2K1/8/QPBQPRNNbp w - - 40 21")
        white_pocket = "qqrbnnpp"
        black_pocket = "bp"
        self.assertEqual(str(board.root().pockets[chess.WHITE]), white_pocket)
        self.assertEqual(str(board.root().pockets[chess.BLACK]), black_pocket)
        self.assertEqual(str(board.copy().root().pockets[chess.WHITE]), white_pocket)
        self.assertEqual(str(board.copy().root().pockets[chess.BLACK]), black_pocket)

        board.push_san("N@h6+")
        board.push_san("Kh8")
        board.push_san("R@g8+")
        board.push_san("Rxg8")
        board.push_san("Nxf7#")
        self.assertEqual(str(board.root().pockets[chess.WHITE]), white_pocket)
        self.assertEqual(str(board.root().pockets[chess.BLACK]), black_pocket)
        self.assertEqual(str(board.copy().root().pockets[chess.WHITE]), white_pocket)
        self.assertEqual(str(board.copy().root().pockets[chess.BLACK]), black_pocket)

    def test_root_pockets_are_independent(self):
        board = chess.variant.CrazyhouseBoard("4k3/8/8/8/8/8/8/4K3[N] w - - 0 1")
        start = board.fen()
        board.push_san("N@c3")
        board.root().push_san("N@f3")
        board.pop()
        self.assertEqual(board.fen(), start)

    def test_copy_pockets_are_independent(self):
        board = chess.variant.CrazyhouseBoard()
        board.push_san("e4")
        board.push_san("d5")
        start = board.fen()
        board.push_san("e5")
        other = board.copy()
        other.pop()
        other.push_san("exd5")
        board.pop()
        self.assertEqual(board.fen(), start)

    def test_zh_is_irreversible(self):
        board = chess.variant.CrazyhouseBoard("r3k2r/8/8/8/8/8/8/R3K2R w Qkq - 0 1")
        self.assertTrue(board.is_irreversible(board.parse_san("Ra2")))
        self.assertTrue(board.is_irreversible(board.parse_san("O-O-O")))
        self.assertTrue(board.is_irreversible(board.parse_san("Kd1")))
        self.assertTrue(board.is_irreversible(board.parse_san("Rxa8")))
        self.assertTrue(board.is_irreversible(board.parse_san("Rxh8")))
        self.assertFalse(board.is_irreversible(board.parse_san("Rf1")))
        self.assertFalse(board.is_irreversible(chess.Move.null()))


class GiveawayTestCase(unittest.TestCase):
    def test_pack(self):
        board = chess.variant.GiveawayBoard("6k1/8/8/8/8/8/1K~6/R3K2R w KQ - 0 1")
        packed = bytes.fromhex("4000000000000291adad0b00008100000000000002")
        self.assertEqual(board.pack(), packed)
        unpacked = chess.variant.from_packed(packed)
        self.assertIs(type(unpacked), chess.variant.GiveawayBoard)
        self.assertEqual(unpacked, board)
        self.assertEqual(unpacked.promoted, chess.BB_B2)

    def test_antichess_pgn(self):
        with open("data/pgn/antichess-programfox.pgn") as pgn:
            game = chess.pgn.read_game(pgn)
            self.assertEqual(game.end().board().fen(), "8/2k5/8/8/8/8/6b1/8 w - - 0 32")

            game = chess.pgn.read_game(pgn)
            self.assertEqual(game.end().board().fen(), "8/6k1/3K4/8/8/3k4/8/8 w - - 4 33")


if __name__ == "__main__":
    unittest.main()
