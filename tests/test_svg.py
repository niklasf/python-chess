import unittest

import chess
import chess.pgn
import chess.svg


class SvgTestCase(unittest.TestCase):
    def test_svg_board(self):
        svg = chess.BaseBoard("4k3/8/8/8/8/8/8/4KB2")._repr_svg_()
        self.assertIn("white bishop", svg)
        self.assertNotIn("black queen", svg)

    def test_svg_arrows(self):
        svg = chess.svg.board(arrows=[(chess.A1, chess.A1)])
        self.assertIn("<circle", svg)
        self.assertNotIn("<line", svg)

        svg = chess.svg.board(arrows=[chess.pgn.Arrow(chess.A1, chess.H8)])
        self.assertNotIn("<circle", svg)
        self.assertIn("<line", svg)

    def test_svg_arrows_custom_color_opacity(self):
        # Like the predefined colors, a custom color with an alpha channel is
        # split into color and opacity, for renderers that only support
        # SVG Tiny.
        svg = chess.svg.board(arrows=[chess.pgn.Arrow(chess.E4, chess.F6, color="#0000cccc"), chess.pgn.Arrow(chess.A1, chess.A1, color="#0000cccc")])
        self.assertNotIn("#0000cccc", svg)
        self.assertIn('stroke="#0000cc" opacity="0.8" stroke-width="9.0"', svg)
        self.assertIn('fill="#0000cc" opacity="0.8" class="arrow"', svg)
        self.assertIn('stroke="#0000cc" opacity="0.8" fill="none" class="circle"', svg)

    def test_svg_piece(self):
        svg = chess.svg.piece(chess.Piece.from_symbol("K"))
        self.assertIn('id="white-king"', svg)


if __name__ == "__main__":
    unittest.main()
