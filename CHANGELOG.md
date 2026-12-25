# Changelog for python-chess

## v2.1.0 (26th Dec 2026)

### New features

- Implement https://backscattering.de/chess/packed-moves/ as
  `Board.pack_variation()` and `Board.unpack_variation()`.

### Bugfixes

- Fix `set_epd()` and `from_epd()` handling of castling moves written with zeros.
- Fix `set_epd()` and `from_epd()` handling of Chess960 castling moves.
- Engine: `SimpleEngine` timeout now also applies to searches limited by clock.
- Engine: Cancelling `AnalysisResult.wait()` no longer cancels the result for
  other callers.
- Engine: Accumulate UCI `currline` and `refutation` across info messages.
- Engine: Parse UCI `currline` without CPU number.
- Engine: Fix case-insensitive merging of UCI options.
- Engine: Fix XBoard depth limit leaking into following searches.
- Engine: Fix parsing of XBoard options with spaces in names and values.
- PGN: Fix `Game.accept()` with `BoardBuilder` and `HeadersBuilder`.
- PGN: Fix move numbers when reusing an exporter for multiple games.
- SVG: Fix custom arrow colors with alpha for SVG Tiny renderers (e.g., Qt).
- Three-check, Crazyhouse: Fix `apply_mirror()` not swapping remaining checks
  and pockets.
- Crazyhouse: Fix moves on a `root()` or `copy()` corrupting pockets in the
  move history of the original board.

## v2.0.0 (6th Dec 2026)

This is the first release with unforced breaking changes in years,
but incremental changes instead of a sweeping refactor.
The migration can be almost completely driven by type checking.

It also brings modest peformance improvements for move generation and
PGN parsing, around ~25%.

(I do think exploring larger refactorings could be useful in the future,
especially to move towards some optional native code, or full bindings to
native libraries.)

### Breaking changes not caught statically

- Removed deprecated `chess.pgn.BaseVisitor.parse_san()`. Check that you
  don't rely on silently ignored overrides.
- `chess.pgn`: Stricter time control parsing.
- `chess.engine.Wdl` no longer equal and otherwise interchangeable with tuples.

### Breaking changes caught statically

- Now requires Python 3.11+, dropping support for Python versions past end
  of life (Python 3.8, 3.9, 3.10).
- `Status` flags reworked (with removals, renames and additions).
- Pass `Board.epd()` operations as a dictionary instead of kwargs.
- Keyword-only `promoted` for `Board.set_piece_at()`,
  `chess960` for `Board.xboard()`.
- Some types are conceptually or truly frozen/immutable: `Piece`,
  `Move`, engine scores (`Cp`, `Mate`, `PovScore`, `Wdl`, ...).
- Removed `SQUARES_180` (now called `SQUARES_MIRRORED`, which
  better describes what the values actually were).
- Removed `chess.engine.DefaultEventLoopPolicy`. No longer needed.
- PGN: Comments are now in lists (e.g., any number of `GameNode.comments`
  instead of `GameNode.comment`).
- PGN: Only `ChildNode` has starting comments, added `starting_nags`.
- PGN: Major changes to previously undocumented time control parsing:
  `parse_time_control()` and `TimeControlType` removed,
  use `TimeControl.from_pgn()` / `.pgn()`,
  `Game.time_control()` may return `None`.
- Engine: `Protocol.options` is now an abstract property.
- SVG: Moved `chess.svg.Arrow` to `chess.pgn`.
- SVG: Removed `chess.svg.board(..., flipped)`. Use `orientation`.

### New features

- `chess.chesstb`: ChessTB endgame tablebase probing.
- Pack moves/boards to compact binary (`.pack()`, `.unpack()`,
  `.from_packed()`).
- `Board.gives_checkmate()`.
- `Board.piece_count()`.
- Rank/file constants, `parse_file()` / `parse_rank()`,
  `file_name()` / `rank_name()`.
- `square_flip_{vertical,horizontal,diagonal,anti_diagonal}()`,
  more square/bitboard transformations.
- `chess.ByColor` typing.
- PGN: Standalone comment parsing (`chess.pgn.Comment`).
- PGN: `Game.set_time_control()`.
- Engine: UCI `movesleft` info.
- Engine: Accept `a1a1` as UCI null move (lc0).
- Engine: Updated WDL models (`sf16.1` ... `sf19`). New default is `sf19` and
  uses a new `material` parameter.
- SVG: `coordinates="inside"`.
- Faster `board_fen()`.
- Explicitly support Python 3.14 and 3.15.

### Bugfixes

- `variation_san()` puts space after ellipsis for black.
- Fifty-move claim now allowed ahead of checkmating/stalemating move.
- Positions with multiple stepping checkers invalid.
- Fix `set_epd()` and `from_epd()` handling of invalid opcode without operand.
- Fix `set_epd()` and `from_epd()` handling of null moves.
- Multiple kings per color now handled consistently (e.g., `is_legal()` exactly
  when listed by `generate_legal_moves()`).
- Engine: Fix cancellation of queued commands.
- Engine: Fix early cancel of search.
- Engine: Set `Hash` after `Threads`.
- Engine: Clear `lowerbound` / `upperbound` from `InfoDict`
  when non-bound scores are received (and add explicit typing for them).
- PGN: Handle unescaped quotes in headers.
- PGN: Handle tag pairs with leading whitespace.
- PGN: Fix handling of line breaks in headers.
- PGN: Fix handling of variations after illegal moves.
- PGN: Fix starting comments leaking out of empty variations.
- PGN: Fix `set_eval()` dropping mate in 0.
- PGN: Fix `set_clock()` when seconds round up to 60.
- PGN: Fix handling of curly braces in comments.
- PGN: Fix handling of `board_stack` on skipped games.
- Gaviota: Fix tables opened as writable.
- Atomic: Fix en passant not validated with variant rules.
- Suicide chess: Preserve castling rights for promoted kings.
- Antichess: Reject positions where empty side is not to move.

### For working on python-chess

- Switched packaging to `pyproject.toml`, `uv` recommended.
- Now using `ruff` for linting and formatting.

## v1.x.x

See [`CHANGELOG-v1.rst`](CHANGELOG-v1.rst) for changes up to v1.11.2.
