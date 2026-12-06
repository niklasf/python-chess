import os
import os.path
import pathlib
import shutil
import tempfile
import threading
import unittest

import chess
import chess.chesstb


class ChesstbTestCase(unittest.TestCase):
    def copy_tables(self, *kinds, flat=False):
        # The test tables of the given kinds, in their subdirectories or all
        # in one directory.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for kind in kinds:
            target = directory.name if flat else os.path.join(directory.name, kind)
            shutil.copytree(os.path.join("data", "chesstb", kind), target, dirs_exist_ok=True)
        return pathlib.Path(directory.name)

    def test_probe(self):
        with chess.chesstb.open_tablebase("data/chesstb") as tables:
            board = chess.Board("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1")
            self.assertEqual(tables.probe_wdl(board), 2)
            self.assertEqual(tables.probe_dtz(board), 19)
            self.assertEqual(tables.probe_dtm(board), 19)
            self.assertEqual(tables.probe_dtm50(board), 19)
            self.assertEqual(tables.probe_dtc(board), (0, 19))

            board = chess.Board("8/8/8/5k2/8/8/1Q6/K7 b - - 0 1")
            self.assertEqual(tables.probe_wdl(board), -2)
            self.assertEqual(tables.probe_dtz(board), -20)
            self.assertEqual(tables.probe_dtm(board), -20)
            self.assertEqual(tables.probe_dtm50(board), -20)

            board = chess.Board("8/8/8/8/8/2k5/2N5/KB6 w - - 0 1")
            self.assertEqual(tables.probe_wdl(board), 2)
            self.assertEqual(tables.probe_dtm(board), 61)

            board = chess.Board("8/8/8/k7/8/8/K4P2/8 w - - 0 1")
            self.assertEqual(tables.probe_dtc(board), (4, 23))
            self.assertEqual(tables.probe_dtm(board), 51)

    def test_probe_result(self):
        with chess.chesstb.open_tablebase("data/chesstb") as tables:
            board = chess.Board("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1")
            self.assertEqual(tables.probe(board), chess.chesstb.ProbeResult(wdl=2, wdl50=2, dtz=19, dtc=(0, 19), dtm=19, dtm50=19))

            # The clock decides wdl50, dtc and dtm50.
            board.halfmove_clock = 90
            result = chess.chesstb.ProbeResult(wdl=2, wdl50=0, dtz=19, dtc=(0, 0), dtm=19, dtm50=0)
            self.assertEqual(tables.probe(board), result)
            board.halfmove_clock = 0
            self.assertEqual(tables.probe(board, rule50=90), result)
            self.assertEqual(tables.probe_dtm50(board, rule50=90), 0)
            self.assertEqual(tables.probe_dtc(board, rule50=90), (0, 0))

    def test_missing_table(self):
        with chess.chesstb.open_tablebase("data/chesstb") as tables:
            board = chess.Board("7k/8/8/8/8/8/3QQQQ1/K7 w - - 0 1")
            self.assertEqual(tables.probe(board), chess.chesstb.ProbeResult())
            with self.assertRaises(chess.chesstb.MissingTableError):
                tables.probe_wdl(board)
            with self.assertRaises(chess.chesstb.MissingTableError):
                tables.probe_dtc(board)
            self.assertIsNone(tables.get_wdl(board))
            self.assertIsNone(tables.get_dtz(board))
            self.assertEqual(tables.get_dtm(board, 0), 0)

    def test_directories(self):
        board = chess.Board("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1")

        # Table files directly in the directory.
        with chess.chesstb.open_tablebase(self.copy_tables("wdl", "dtz", flat=True)) as tables:
            self.assertEqual(tables.probe_wdl(board), 2)
            self.assertEqual(tables.probe_dtz(board), 19)

        # No tables is not an error.
        with chess.chesstb.open_tablebase(self.copy_tables()) as tables:
            self.assertIsNone(tables.get_wdl(board))
            tables.add_directory("data/chesstb")
            tables.add_directory("data/chesstb")
            self.assertEqual(tables.probe_wdl(chess.Board("8/8/8/4k3/8/8/2R5/K7 w - - 0 1")), 2)

    def test_dtm_without_dtm50(self):
        with chess.chesstb.open_tablebase(self.copy_tables("wdl", "dtz", "dtm")) as tables:
            self.assertEqual(tables.probe_dtm(chess.Board("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1")), 19)
            self.assertEqual(tables.probe_dtm(chess.Board("8/8/8/5k2/8/8/1Q6/K7 b - - 0 1")), -20)
            self.assertEqual(tables.probe_dtm(chess.Board("8/8/8/8/8/2k5/2N5/KB6 w - - 0 1")), 61)
            # The whole mate fits the clock.
            self.assertEqual(tables.probe_dtm50(chess.Board("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1")), 19)

    def test_dtm_from_dtm50(self):
        with chess.chesstb.open_tablebase(self.copy_tables("wdl", "dtm50")) as tables:
            self.assertEqual(tables.probe_dtm(chess.Board("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1")), 19)
            self.assertEqual(tables.probe_dtm(chess.Board("8/8/8/5k2/8/8/1Q6/K7 b - - 0 1")), -20)

    def test_dtc_without_dtc(self):
        with chess.chesstb.open_tablebase(self.copy_tables("wdl", "dtz", "dtm", "dtm50")) as tables:
            board = chess.Board("8/8/8/k7/8/8/K4P2/8 w - - 0 1")
            with self.assertRaises(chess.chesstb.MissingTableError):
                tables.probe_dtc(board)
            self.assertEqual(tables.probe_dtz(board), 19)

    def test_case_insensitive_filesystem(self):
        # The table for a castling right (KrK) must not be found as KRK.
        directory = self.copy_tables("wdl")
        if not os.path.exists(directory / "wdl" / "krk.lzw"):
            self.skipTest("case-sensitive filesystem")
        with chess.chesstb.open_tablebase(directory) as tables:
            board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w Q - 0 1")
            self.assertIsNone(tables.get_wdl(board))
            board.castling_rights = chess.BB_EMPTY
            self.assertEqual(tables.probe_wdl(board), 2)

    def test_close(self):
        board = chess.Board("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1")
        tables = chess.chesstb.open_tablebase("data/chesstb")
        result = tables.probe(board)
        tables.close()
        self.assertEqual(tables.probe(board), result)
        tables.close()

    def test_concurrent_probe(self):
        # The barrier puts all threads on the first open of these tables at
        # once, and the 1-byte cache makes eviction race decoding.
        queries = [
            ("8/8/8/5k2/8/8/1Q6/K7 w - - 0 1", 0),
            ("8/8/8/5k2/8/8/1Q6/K7 b - - 0 1", 0),
            ("8/8/8/3k4/8/8/4P3/K7 w - - 0 1", 0),
            ("8/8/8/4k3/8/8/Q7/K7 w - - 10 30", 10),
            ("8/8/8/4k3/8/8/2R5/K7 b - - 0 1", 0),
            ("8/8/8/4k3/8/8/2B5/K7 w - - 0 1", 0),
            ("8/8/8/4k3/8/8/2N5/K7 w - - 0 1", 0),
        ]

        def answers(tables):
            return [tables.probe(chess.Board(fen), rule50) for fen, rule50 in queries]

        with chess.chesstb.open_tablebase("data/chesstb") as tables:
            expected = answers(tables)

        num_threads = 4
        barrier = threading.Barrier(num_threads)
        results = [None] * num_threads
        errors = []

        with chess.chesstb.open_tablebase("data/chesstb", block_cache_bytes=1) as tables:

            def worker(i):
                try:
                    barrier.wait(timeout=30)
                    results[i] = answers(tables)
                except BaseException as e:
                    errors.append(e)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(num_threads)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=60)
            self.assertEqual([t.name for t in threads if t.is_alive()], [], "deadlocked")
            self.assertEqual(errors, [])
            for got in results:
                self.assertEqual(got, expected)


if __name__ == "__main__":
    unittest.main()
