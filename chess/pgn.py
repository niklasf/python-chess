from __future__ import annotations

import abc
import dataclasses
import enum
import itertools
import logging
import re
import typing

import chess
import chess.engine

from typing import Any, Generic, Literal, Self, TextIO, TypeVar
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
from chess import Color, Square

if typing.TYPE_CHECKING:
    from typing_extensions import override
else:
    F = typing.TypeVar("F", bound=Callable[..., Any])

    def override(fn: F, /) -> F:
        return fn


LOGGER = logging.getLogger(__name__)


# Reference of Numeric Annotation Glyphs (NAGs):
# https://en.wikipedia.org/wiki/Numeric_Annotation_Glyphs

NAG_NULL = 0

NAG_GOOD_MOVE = 1
"""A good move. Can also be indicated by ``!`` in PGN notation."""

NAG_MISTAKE = 2
"""A mistake. Can also be indicated by ``?`` in PGN notation."""

NAG_BRILLIANT_MOVE = 3
"""A brilliant move. Can also be indicated by ``!!`` in PGN notation."""

NAG_BLUNDER = 4
"""A blunder. Can also be indicated by ``??`` in PGN notation."""

NAG_SPECULATIVE_MOVE = 5
"""A speculative move. Can also be indicated by ``!?`` in PGN notation."""

NAG_DUBIOUS_MOVE = 6
"""A dubious move. Can also be indicated by ``?!`` in PGN notation."""

NAG_FORCED_MOVE = 7
NAG_SINGULAR_MOVE = 8
NAG_WORST_MOVE = 9
NAG_DRAWISH_POSITION = 10
NAG_QUIET_POSITION = 11
NAG_ACTIVE_POSITION = 12
NAG_UNCLEAR_POSITION = 13
NAG_WHITE_SLIGHT_ADVANTAGE = 14
NAG_BLACK_SLIGHT_ADVANTAGE = 15
NAG_WHITE_MODERATE_ADVANTAGE = 16
NAG_BLACK_MODERATE_ADVANTAGE = 17
NAG_WHITE_DECISIVE_ADVANTAGE = 18
NAG_BLACK_DECISIVE_ADVANTAGE = 19

NAG_WHITE_ZUGZWANG = 22
NAG_BLACK_ZUGZWANG = 23

NAG_WHITE_MODERATE_COUNTERPLAY = 132
NAG_BLACK_MODERATE_COUNTERPLAY = 133
NAG_WHITE_DECISIVE_COUNTERPLAY = 134
NAG_BLACK_DECISIVE_COUNTERPLAY = 135
NAG_WHITE_MODERATE_TIME_PRESSURE = 136
NAG_BLACK_MODERATE_TIME_PRESSURE = 137
NAG_WHITE_SEVERE_TIME_PRESSURE = 138
NAG_BLACK_SEVERE_TIME_PRESSURE = 139

NAG_NOVELTY = 146


# Until a quote closes the value, but only if followed by ] or the end of the
# line (ignoring whitespace).
_TAG_REGEX = re.compile(r"""\s*\[([A-Za-z0-9][A-Za-z0-9_+#=:-]*)\s+"([^"\\\r\n]*(?:(?:\\[^\r\n]|"(?![ \t\r]*(?:\]|$)))[^"\\\r\n]*)*)"[ \t\r]*(?:\]|$)""")

_TAG_NAME_REGEX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_+#=:-]*\Z")

_TAG_UNESCAPE_REGEX = re.compile(r"\\([\"\\])")

_MOVETEXT_REGEX = re.compile(
    r"""
    (?P<san>
        [NBKRQ]?[a-h]?[1-8]?[\-x]?[a-h][1-8](?:=?[nbrqkNBRQK])?
        |[PNBRQK]?@[a-h][1-8]
        |--
        |Z0
        |0000
        |@@@@
        |O-O(?:-O)?
        |0-0(?:-0)?
    )
    |(?P<comment>\{[^}]*\}?)
    |(?P<rest_of_line_comment>;.*)
    |(?P<nag>\$[0-9]+)
    |(?P<begin_variation>\()
    |(?P<end_variation>\))
    |(?P<result>\*|1-0|0-1|1/2-1/2)
    |(?P<suffix_annotation>[\?!]{1,2})
    """,
    re.DOTALL | re.VERBOSE,
)

_SUFFIX_ANNOTATION_NAGS = {
    "?": NAG_MISTAKE,
    "??": NAG_BLUNDER,
    "!": NAG_GOOD_MOVE,
    "!!": NAG_BRILLIANT_MOVE,
    "!?": NAG_SPECULATIVE_MOVE,
    "?!": NAG_DUBIOUS_MOVE,
}

_SKIP_MOVETEXT_REGEX = re.compile(r""";|\{|\}""")


_ANNOTATION_PATTERN = r"""
    \[%(?:
        eval\s(?:
            \#(?P<mate>[+-]?\d+)
            |(?P<cp>[+-]?(?:\d{0,10}\.\d{1,2}|\d{1,10}\.?))
        )(?:
            ,(?P<depth>\d+)
        )?
        |(?P<clock>clk|emt)\s(?P<hours>\d+):(?P<minutes>\d+):(?P<seconds>\d+(?:\.\d*)?)
        |(?:csl|cal)\s(?P<arrows>
            [RGYB][a-h][1-8](?:[a-h][1-8])?
            (?:,[RGYB][a-h][1-8](?:[a-h][1-8])?)*
        )
    )\]
"""

# A single annotation, with at most one surrounding whitespace character on
# each side.
_ANNOTATION_REGEX = re.compile(rf"(?P<prefix>\s?){_ANNOTATION_PATTERN}(?P<suffix>\s?)", re.VERBOSE)

# A run of annotations, including all surrounding whitespace.
_ANNOTATIONS_REGEX = re.compile(rf"\s*(?:{_ANNOTATION_PATTERN}\s*)+", re.VERBOSE)

_AnnotationKind = Literal["eval", "clk", "emt", "arrows"]

_TIME_CONTROL_PART_REGEX = re.compile(
    r"""
    (?:(?P<moves>[1-9][0-9]*)/)?
    (?P<time>[0-9]+)
    (?:\+(?P<bonus>[0-9]+(?:\.[0-9]+)?)(?P<delay>[dD])?)?
    """,
    re.VERBOSE,
)


def _annotation_kind(match: re.Match[str]) -> _AnnotationKind:
    if match.group("clock"):
        return typing.cast(_AnnotationKind, match.group("clock"))
    elif match.group("arrows"):
        return "arrows"
    else:
        return "eval"


def _annotations(kind: _AnnotationKind, text: str) -> Iterator[re.Match[str]]:
    return (match for match in _ANNOTATION_REGEX.finditer(text) if _annotation_kind(match) == kind)


def _last_annotation(kind: _AnnotationKind, text: str) -> re.Match[str] | None:
    match = None
    for match in _annotations(kind, text):
        pass
    return match


def _remove_annotations(comment: str) -> str:
    # Remove all valid annotations. Whitespace around removed annotations is
    # collapsed into a single space, or a line break if there was one.
    return _ANNOTATIONS_REGEX.sub(lambda match: "\n" if "\n" in match.group(0) else " ", comment).strip()


def _parse_eval(match: re.Match[str], turn: Color | None) -> chess.engine.PovScore | None:
    # Returns the score from the point of view of White.
    if match.group("mate"):
        mate = int(match.group("mate"))
        if mate == 0:
            # Resolve this ambiguity in the specification in favor of
            # standard chess: The player to move after mate is the player
            # who has been mated.
            if turn is None:
                return None
            score: chess.engine.Score = chess.engine.Mate(0) if turn == chess.WHITE else chess.engine.MateGiven
        else:
            score = chess.engine.Mate(mate)
    else:
        score = chess.engine.Cp(round(float(match.group("cp")) * 100))
    return chess.engine.PovScore(score, chess.WHITE)


def _parse_eval_depth(match: re.Match[str]) -> int | None:
    return int(match.group("depth")) if match.group("depth") else None


def _format_eval(score: chess.engine.PovScore, depth: int | None, turn: Color | None) -> str:
    depth_suffix = "" if depth is None else f",{max(depth, 0):d}"
    cp = score.white().score()
    mate = score.white().mate()
    if cp is not None:
        return f"[%eval {float(cp) / 100:.2f}{depth_suffix}]"
    elif mate is not None and (mate != 0 or turn is None or score.pov(turn) == chess.engine.Mate(0)):
        return f"[%eval #{mate}{depth_suffix}]"
    else:
        return ""


def _parse_clock(match: re.Match[str]) -> float:
    return int(match.group("hours")) * 3600 + int(match.group("minutes")) * 60 + float(match.group("seconds"))


def _format_clock(command: str, seconds: float) -> str:
    # nearest ms, otherwise 59.9996 becomes an invalid :60
    seconds = round(max(0, seconds), 3)
    hours = int(seconds // 3600)
    minutes = int(seconds % 3600 // 60)
    seconds = seconds % 3600 % 60
    seconds_part = f"{seconds:06.3f}".rstrip("0").rstrip(".")
    return f"[%{command} {hours:d}:{minutes:02d}:{seconds_part}]"


def _format_arrows(arrows: Iterable[Arrow]) -> list[str]:
    csl: list[str] = []
    cal: list[str] = []
    for arrow in arrows:
        (csl if arrow.tail == arrow.head else cal).append(arrow.pgn())
    commands = []
    if csl:
        commands.append(f"[%csl {','.join(csl)}]")
    if cal:
        commands.append(f"[%cal {','.join(cal)}]")
    return commands


def _standardize_comments(comment: str | list[str]) -> list[str]:
    return [] if not comment else [comment] if isinstance(comment, str) else comment


TAG_ROSTER = ["Event", "Site", "Date", "Round", "White", "Black", "Result"]


class SkipType(enum.Enum):
    SKIP = None


SKIP = SkipType.SKIP


ResultT = TypeVar("ResultT", covariant=True)


@dataclasses.dataclass
class TimeControlPart:
    """A period of a :class:`~chess.pgn.TimeControl`."""

    moves: int | None = None
    """
    Number of moves to be played in this period, or ``None`` for the rest
    of the game (sudden death).
    """

    time: int = 0
    """Time for the period in seconds."""

    increment: float = 0
    """Seconds (possibly fractional) added after each move."""

    delay: float = 0
    """
    Seconds (possibly fractional) of delay before the clock starts running
    on each move. Not part of the PGN standard, but commonly written as
    ``+5d``.
    """


@dataclasses.dataclass
class TimeControl:
    """
    A time control, as given in the ``TimeControl`` header of a PGN.

    Use :func:`~chess.pgn.TimeControl.from_pgn()` and
    :func:`~chess.pgn.TimeControl.pgn()` to convert from and to the
    `PGN format <https://www.saremba.de/chessgml/standards/pgn/pgn-complete.htm#c9.6>`_,
    e.g., ``40/7200:3600+30``.

    Sandclock time controls (like ``*180``) are not supported.
    """

    parts: list[TimeControlPart] = dataclasses.field(default_factory=list)
    """The periods of the time control. Empty for no time limit."""

    @classmethod
    def from_pgn(cls, pgn: str) -> Self:
        """
        Parses a PGN ``TimeControl`` header value.

        ``-`` yields a time control without parts (no time limit).

        :raises: :exc:`ValueError` if the time control is invalid. This
            includes ``?`` (unknown), which is not a time control.
        """
        tc = cls()

        if pgn == "-":
            return tc

        for text in pgn.split(":"):
            match = _TIME_CONTROL_PART_REGEX.fullmatch(text)
            if not match:
                raise ValueError(f"invalid time control: {pgn!r}")

            part = TimeControlPart(moves=int(match.group("moves")) if match.group("moves") else None, time=int(match.group("time")))
            if match.group("bonus"):
                if match.group("delay"):
                    part.delay = float(match.group("bonus"))
                else:
                    part.increment = float(match.group("bonus"))
            tc.parts.append(part)

        for part in tc.parts[:-1]:
            if part.moves is None:
                raise ValueError(f"only last part of time control can be sudden death: {pgn!r}")

        return tc

    def pgn(self) -> str:
        """
        Formats the time control as a PGN ``TimeControl`` header value.

        A time control without parts (no time limit) is formatted as ``-``.

        :raises: :exc:`ValueError` if the time control cannot be represented
            in PGN: only the last part can be sudden death, and a part
            cannot have both an increment and a delay.
        """
        if not self.parts:
            return "-"

        for part in self.parts[:-1]:
            if part.moves is None:
                raise ValueError(f"only last part of time control can be sudden death: {self!r}")

        def _format_seconds(seconds: float) -> str:
            return f"{seconds:.3f}".rstrip("0").rstrip(".")

        def _format_part(part: TimeControlPart) -> str:
            if part.increment and part.delay:
                raise ValueError(f"time control part cannot have both increment and delay: {part!r}")
            text = f"{part.time}" if part.moves is None else f"{part.moves}/{part.time}"
            if part.increment:
                text += f"+{_format_seconds(part.increment)}"
            elif part.delay:
                text += f"+{_format_seconds(part.delay)}d"
            return text

        return ":".join(_format_part(part) for part in self.parts)

    def __str__(self) -> str:
        return self.pgn()


class Arrow:
    """Details of an arrow to be drawn."""

    tail: Square
    """Start square of the arrow."""

    head: Square
    """End square of the arrow."""

    color: str
    """Arrow color."""

    def __init__(self, tail: Square, head: Square, *, color: str = "green") -> None:
        self.tail = tail
        self.head = head
        self.color = color

    def pgn(self) -> str:
        """
        Returns the arrow in the format used by ``[%csl ...]`` and
        ``[%cal ...]`` PGN annotations, e.g., ``Ga1`` or ``Ya2h2``.

        Colors other than ``red``, ``yellow``, and ``blue`` default to green.
        """
        if self.color == "red":
            color = "R"
        elif self.color == "yellow":
            color = "Y"
        elif self.color == "blue":
            color = "B"
        else:
            color = "G"

        if self.tail == self.head:
            return f"{color}{chess.SQUARE_NAMES[self.tail]}"
        else:
            return f"{color}{chess.SQUARE_NAMES[self.tail]}{chess.SQUARE_NAMES[self.head]}"

    def __str__(self) -> str:
        return self.pgn()

    def __repr__(self) -> str:
        return f"Arrow({chess.SQUARE_NAMES[self.tail].upper()}, {chess.SQUARE_NAMES[self.head].upper()}, color={self.color!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Arrow):
            return NotImplemented
        return (self.tail, self.head, self.color) == (other.tail, other.head, other.color)

    def __hash__(self) -> int:
        return hash((self.tail, self.head, self.color))

    @classmethod
    def from_pgn(cls, pgn: str) -> Arrow:
        """
        Parses an arrow from the format used by ``[%csl ...]`` and
        ``[%cal ...]`` PGN annotations, e.g., ``Ga1`` or ``Ya2h2``.

        Also allows skipping the color prefix, defaulting to green.

        :raises: :exc:`ValueError` if the format is invalid.
        """
        if pgn.startswith("G"):
            color = "green"
            pgn = pgn[1:]
        elif pgn.startswith("R"):
            color = "red"
            pgn = pgn[1:]
        elif pgn.startswith("Y"):
            color = "yellow"
            pgn = pgn[1:]
        elif pgn.startswith("B"):
            color = "blue"
            pgn = pgn[1:]
        else:
            color = "green"

        tail = chess.parse_square(pgn[:2])
        head = chess.parse_square(pgn[2:]) if len(pgn) > 2 else tail
        return cls(tail, head, color=color)


@dataclasses.dataclass
class Comment:
    """
    A PGN comment, split into its text and the embedded annotations, like
    ``[%eval ...]``, ``[%clk ...]``, ``[%emt ...]``, ``[%csl ...]``, and
    ``[%cal ...]``.

    >>> import chess.pgn
    >>>
    >>> comment = chess.pgn.Comment.from_pgn("[%eval -0.50] [%clk 0:01:23] Black is slightly worse [%cal Rd1d4]")
    >>> comment.text
    'Black is slightly worse'
    >>> comment.clock
    83.0
    >>> comment.pgn()
    'Black is slightly worse [%cal Rd1d4] [%eval -0.50] [%clk 0:01:23]'
    """

    text: str = ""
    """
    The text of the comment, with the annotations that are parsed into the
    other fields removed. Unknown commands remain in the text.
    """

    _: dataclasses.KW_ONLY

    arrows: list[Arrow] = dataclasses.field(default_factory=list)
    """Arrows and highlighted squares from ``[%csl ...]`` and ``[%cal ...]``."""

    eval: chess.engine.PovScore | None = None
    """The evaluation from ``[%eval ...]``."""

    eval_depth: int | None = None
    """The depth of the evaluation from ``[%eval ...]``, if any."""

    clock: float | None = None
    """
    The player's remaining time to the next time control after the move, in
    seconds, from ``[%clk ...]``.
    """

    emt: float | None = None
    """The player's elapsed move time in seconds, from ``[%emt ...]``."""

    @classmethod
    def from_pgn(cls, comment: str, *, turn: Color | None = None) -> Self:
        """
        Parses a comment (without the surrounding braces).

        Valid annotations are removed from the text. Unknown and invalid
        commands remain in the text. If an annotation that can only have a single
        value occurs multiple times, the last one wins.

        PGN represents mate with ``[%eval #0]``, from the point of view of the
        side to move. Pass *turn* to resolve it. Otherwise ``[%eval #0]`` is
        ignored.
        """
        eval_match = _last_annotation("eval", comment)
        clock_match = _last_annotation("clk", comment)
        emt_match = _last_annotation("emt", comment)
        eval = _parse_eval(eval_match, turn) if eval_match else None

        text = _remove_annotations(comment)

        return cls(
            text,
            arrows=[Arrow.from_pgn(arrow) for match in _annotations("arrows", comment) for arrow in match.group("arrows").split(",")],
            eval=eval,
            eval_depth=_parse_eval_depth(eval_match) if eval_match and eval is not None else None,
            clock=_parse_clock(clock_match) if clock_match else None,
            emt=_parse_clock(emt_match) if emt_match else None,
        )

    def pgn(self) -> str:
        """
        Returns the comment in PGN format (without the surrounding braces):
        The text followed by the annotations.
        """
        parts = [self.text.replace("{", "").replace("}", "")] if self.text else []
        parts.extend(_format_arrows(self.arrows))
        if self.eval is not None:
            eval = _format_eval(self.eval, self.eval_depth, None)
            if eval:
                parts.append(eval)
        if self.emt is not None:
            parts.append(_format_clock("emt", self.emt))
        if self.clock is not None:
            parts.append(_format_clock("clk", self.clock))
        return " ".join(parts)

    def __str__(self) -> str:
        return self.pgn()


class _AcceptFrame:
    def __init__(self, node: ChildNode, *, is_variation: bool = False, sidelines: bool = True):
        self.state = "pre"
        self.node = node
        self.is_variation = is_variation
        self.variations = iter(itertools.islice(node.parent.variations, 1, None) if sidelines else [])
        self.in_variation = False


class GameNode(abc.ABC):
    variations: list[ChildNode]
    """A list of child nodes."""

    def __init__(self, *, comment: str | list[str] = "", nags: Iterable[int] = []) -> None:
        self.variations = []

        # Most nodes have no comments and no NAGs. The containers are created
        # when first needed.
        self._comments: list[str] | None = _standardize_comments(comment) if comment else None
        self._nags: set[int] | None = set(nags) if nags else None  # ty: ignore[truthiness-test-of-iterable]

    @property
    def comments(self) -> list[str]:
        """
        Comments that go behind the move leading to this node. Comments
        that occur before any moves are assigned to the root node.
        """
        if self._comments is None:
            self._comments = []
        return self._comments

    @comments.setter
    def comments(self, comments: list[str]) -> None:
        self._comments = comments

    @property
    def nags(self) -> set[int]:
        """
        A set of NAGs as integers, going behind the move leading to this node.
        NAGs that occur before any moves are assigned to the root node, where
        they annotate the starting position.
        """
        if self._nags is None:
            self._nags = set()
        return self._nags

    @nags.setter
    def nags(self, nags: set[int]) -> None:
        self._nags = nags

    @property
    @abc.abstractmethod
    def parent(self) -> GameNode | None:
        """The parent node or ``None`` if this is the root node of the game."""

    @property
    @abc.abstractmethod
    def move(self) -> chess.Move | None:
        """
        The move leading to this node or ``None`` if this is the root node of
        the game.
        """

    @abc.abstractmethod
    def board(self) -> chess.Board:
        """
        Gets a board with the position of the node.

        For the root node, this is the default starting position (for the
        ``Variant``) unless the ``FEN`` header tag is set.

        It's a copy, so modifying the board will not alter the game.

        Complexity is `O(n)`.
        """

    @abc.abstractmethod
    def ply(self) -> int:
        """
        Returns the number of half-moves up to this node, as indicated by
        fullmove number and turn of the position.
        See :func:`chess.Board.ply()`.

        Usually this is equal to the number of parent nodes, but it may be
        more if the game was started from a custom position.

        Complexity is `O(n)`.
        """

    def turn(self) -> Color:
        """
        Gets the color to move at this node. See :data:`chess.Board.turn`.

        Complexity is `O(n)`.
        """
        return self.ply() % 2 == 0

    def root(self) -> GameNode:
        node = self
        while node.parent:
            node = node.parent
        return node

    def game(self) -> Game:
        """
        Gets the root node, i.e., the game.

        Complexity is `O(n)`.
        """
        root = self.root()
        assert isinstance(root, Game), "GameNode not rooted in Game"
        return root

    def end(self) -> GameNode:
        """
        Follows the main variation to the end and returns the last node.

        Complexity is `O(n)`.
        """
        node = self

        while node.variations:
            node = node.variations[0]

        return node

    def is_end(self) -> bool:
        """
        Checks if this node is the last node in the current variation.

        Complexity is `O(1)`.
        """
        return not self.variations

    def starts_variation(self) -> bool:
        """
        Checks if this node starts a variation (and can thus have a starting
        comment). The root node does not start a variation and can have no
        starting comment.

        For example, in ``1. e4 e5 (1... c5 2. Nf3) 2. Nf3``, the node holding
        1... c5 starts a variation.

        Complexity is `O(1)`.
        """
        if not self.parent or not self.parent.variations:
            return False

        return self.parent.variations[0] != self

    def is_mainline(self) -> bool:
        """
        Checks if the node is in the mainline of the game.

        Complexity is `O(n)`.
        """
        node = self

        while node.parent:
            parent = node.parent

            if not parent.variations or parent.variations[0] != node:
                return False

            node = parent

        return True

    def is_main_variation(self) -> bool:
        """
        Checks if this node is the first variation from the point of view of its
        parent. The root node is also in the main variation.

        Complexity is `O(1)`.
        """
        if not self.parent:
            return True

        return not self.parent.variations or self.parent.variations[0] == self

    def __getitem__(self, move: int | chess.Move | GameNode) -> ChildNode:
        try:
            return self.variations[move]  # type: ignore
        except TypeError:
            for variation in self.variations:
                if variation.move == move or variation == move:
                    return variation

        raise KeyError(move)

    def __contains__(self, move: int | chess.Move | GameNode) -> bool:
        try:
            self[move]
        except (IndexError, KeyError):
            return False
        else:
            return True

    def variation(self, move: int | chess.Move | GameNode) -> ChildNode:
        """
        Gets a child node by either the move or the variation index.
        """
        return self[move]

    def has_variation(self, move: int | chess.Move | GameNode) -> bool:
        """Checks if this node has the given variation."""
        return move in self

    def promote_to_main(self, move: int | chess.Move | GameNode) -> None:
        """Promotes the given *move* to the main variation."""
        variation = self[move]
        self.variations.remove(variation)
        self.variations.insert(0, variation)

    def promote(self, move: int | chess.Move | GameNode) -> None:
        """Moves a variation one up in the list of variations."""
        variation = self[move]
        i = self.variations.index(variation)
        if i > 0:
            self.variations[i - 1], self.variations[i] = self.variations[i], self.variations[i - 1]

    def demote(self, move: int | chess.Move | GameNode) -> None:
        """Moves a variation one down in the list of variations."""
        variation = self[move]
        i = self.variations.index(variation)
        if i < len(self.variations) - 1:
            self.variations[i + 1], self.variations[i] = self.variations[i], self.variations[i + 1]

    def remove_variation(self, move: int | chess.Move | GameNode) -> None:
        """Removes a variation."""
        self.variations.remove(self.variation(move))

    def add_variation(
        self,
        move: chess.Move,
        *,
        comment: str | list[str] = "",
        starting_comment: str | list[str] = "",
        nags: Iterable[int] = [],
        starting_nags: Iterable[int] = [],
    ) -> ChildNode:
        """Creates a child node with the given attributes."""
        # Instantiate ChildNode only in this method.
        return ChildNode(self, move, comment=comment, starting_comment=starting_comment, nags=nags, starting_nags=starting_nags)

    def add_main_variation(self, move: chess.Move, *, comment: str = "", nags: Iterable[int] = []) -> ChildNode:
        """
        Creates a child node with the given attributes and promotes it to the
        main variation.
        """
        node = self.add_variation(move, comment=comment, nags=nags)
        self.variations.insert(0, self.variations.pop())
        return node

    def next(self) -> ChildNode | None:
        """
        Returns the first node of the mainline after this node, or ``None`` if
        this node does not have any children.

        Complexity is `O(1)`.
        """
        return self.variations[0] if self.variations else None

    def mainline(self) -> Mainline[ChildNode]:
        """Returns an iterable over the mainline starting after this node."""
        return Mainline(self, lambda node: node)

    def mainline_moves(self) -> Mainline[chess.Move]:
        """Returns an iterable over the main moves after this node."""
        return Mainline(self, lambda node: node.move)

    def add_line(
        self,
        moves: Iterable[chess.Move],
        *,
        comment: str | list[str] = "",
        starting_comment: str | list[str] = "",
        nags: Iterable[int] = [],
        starting_nags: Iterable[int] = [],
    ) -> GameNode:
        """
        Creates a sequence of child nodes for the given list of moves.
        Adds *starting_comment* and *starting_nags* to the first node of the
        line, *comment* and *nags* to the last node of the line, and returns
        the last node.
        """
        node = self

        # Add line.
        first = True
        for move in moves:
            node = node.add_variation(move, starting_comment=starting_comment)
            starting_comment = ""
            if first:
                assert isinstance(node, ChildNode)
                node.starting_nags.update(starting_nags)
                first = False

        # Merge comment and NAGs.
        comments = _standardize_comments(comment)
        node.comments.extend(comments)
        node.nags.update(nags)

        return node

    def eval(self) -> chess.engine.PovScore | None:
        """
        Parses the last valid ``[%eval ...]`` annotation in the comment of
        this node, if any.

        Complexity is `O(n)`.
        """
        match = _last_annotation("eval", " ".join(self.comments))
        if not match:
            return None

        turn = self.turn()
        score = _parse_eval(match, turn)
        assert score is not None
        return chess.engine.PovScore(score.pov(turn), turn)

    def eval_depth(self) -> int | None:
        """
        Parses the last valid ``[%eval ...]`` annotation in the comment of
        this node and returns the corresponding depth, if any.

        Complexity is `O(1)`.
        """
        match = _last_annotation("eval", " ".join(self.comments))
        return _parse_eval_depth(match) if match else None

    def set_eval(self, score: chess.engine.PovScore | None, depth: int | None = None) -> None:
        """
        Replaces the last valid ``[%eval ...]`` annotation in the comment of
        this node (removing any others) or adds a new one.
        """
        eval = "" if score is None else _format_eval(score, depth, self.turn())
        self._replace_or_add_annotation(eval, "eval")

    def arrows(self) -> list[Arrow]:
        """
        Parses all ``[%csl ...]`` and ``[%cal ...]`` annotations in the comment
        of this node.

        Returns a list of :class:`arrows <chess.pgn.Arrow>`.
        """
        arrows = []
        for match in _annotations("arrows", " ".join(self.comments)):
            for group in match.group("arrows").split(","):
                arrows.append(Arrow.from_pgn(group))

        return arrows

    def set_arrows(self, arrows: Iterable[Arrow | tuple[Square, Square]]) -> None:
        """
        Replaces all valid ``[%csl ...]`` and ``[%cal ...]`` annotations in
        the comment of this node or adds new ones.
        """
        standardized: list[Arrow] = []
        for arrow in arrows:
            try:
                tail, head = arrow  # type: ignore
                arrow = Arrow(tail, head)
            except TypeError:
                pass
            standardized.append(arrow)  # type: ignore

        self._replace_or_add_annotation("", "arrows")

        prefix = "".join(_format_arrows(standardized))

        if prefix:
            self.comments.insert(0, prefix)

    def clock(self) -> float | None:
        """
        Parses the last valid ``[%clk ...]`` annotation in the comment of
        this node, if any.

        Returns the player's remaining time to the next time control after this
        move, in seconds.
        """
        match = _last_annotation("clk", " ".join(self.comments))
        return _parse_clock(match) if match else None

    def set_clock(self, seconds: float | None) -> None:
        """
        Replaces the last valid ``[%clk ...]`` annotation in the comment of
        this node (removing any others) or adds a new one.
        """
        clk = "" if seconds is None else _format_clock("clk", seconds)
        self._replace_or_add_annotation(clk, "clk")

    def emt(self) -> float | None:
        """
        Parses the last valid ``[%emt ...]`` annotation in the comment of
        this node, if any.

        Returns the player's elapsed move time use for the comment of this
        move, in seconds.
        """
        match = _last_annotation("emt", " ".join(self.comments))
        return _parse_clock(match) if match else None

    def set_emt(self, seconds: float | None) -> None:
        """
        Replaces the last valid ``[%emt ...]`` annotation in the comment of
        this node (removing any others) or adds a new one.
        """
        emt = "" if seconds is None else _format_clock("emt", seconds)
        self._replace_or_add_annotation(emt, "emt")

    def _replace_or_add_annotation(self, text: str, kind: _AnnotationKind) -> None:
        # Replace the last occurrence, which is the one that counts, and
        # remove all others.
        total = sum(1 for comment in self.comments for _ in _annotations(kind, comment))
        seen = 0

        for index, comment in enumerate(self.comments):
            prefix = ""
            previous_end = -1

            def repl(match: re.Match[str]) -> str:
                nonlocal seen, prefix, previous_end
                if _annotation_kind(match) != kind:
                    return match.group(0)
                seen += 1

                # Treat adjacent annotations of this kind as one, keeping the
                # prefix of the first and the suffix of the last.
                adjacent = match.end("prefix") == previous_end
                if not adjacent:
                    prefix = match.group("prefix")
                previous_end = match.start("suffix")
                suffix = match.group("suffix")
                if text and seen == total:
                    return prefix + text + suffix
                if adjacent and prefix == "\n" and suffix:
                    return prefix
                return prefix and suffix

            edited = _ANNOTATION_REGEX.sub(repl, comment)
            # Removing adjacent annotations can leave behind whitespace.
            self.comments[index] = edited.strip() if edited != comment else comment
        self.comments = list(filter(None, self.comments))

        if not total and text:
            self.comments.append(text)

    @abc.abstractmethod
    def accept(self, visitor: BaseVisitor[ResultT]) -> ResultT:
        """
        Traverses game nodes in PGN order using the given *visitor*. Starts with
        the move leading to this node. Returns the *visitor* result.
        """

    def accept_subgame(self, visitor: BaseVisitor[ResultT]) -> ResultT:
        """
        Traverses headers and game nodes in PGN order, as if the game was
        starting after this node. Returns the *visitor* result.
        """
        if visitor.begin_game() is not SKIP:
            game = self.game()
            board = self.board()

            dummy_game = Game.without_tag_roster()
            dummy_game.setup(board)

            visitor.begin_headers()

            for tagname, tagvalue in game.headers.items():
                if tagname not in dummy_game.headers:
                    visitor.visit_header(tagname, tagvalue)
            for tagname, tagvalue in dummy_game.headers.items():
                visitor.visit_header(tagname, tagvalue)

            if visitor.end_headers() is not SKIP:
                visitor.visit_board(board)

                if self.variations:
                    self.variations[0]._accept(board, visitor)

                visitor.visit_result(game.headers.get("Result", "*"))

        visitor.end_game()
        return visitor.result()

    def __str__(self) -> str:
        return self.accept(StringExporter(columns=None))


class ChildNode(GameNode):
    """
    A child node of a game, with the move leading to it.
    Extends :class:`~chess.pgn.GameNode`.
    """

    def __init__(
        self,
        parent: GameNode,
        move: chess.Move,
        *,
        comment: str | list[str] = "",
        starting_comment: str | list[str] = "",
        nags: Iterable[int] = [],
        starting_nags: Iterable[int] = [],
    ) -> None:
        super().__init__(comment=comment, nags=nags)
        self._parent = parent
        self._move = move
        self.parent.variations.append(self)

        self._starting_comments: list[str] | None = _standardize_comments(starting_comment) if starting_comment else None
        self._starting_nags: set[int] | None = set(starting_nags) if starting_nags else None  # ty: ignore[truthiness-test-of-iterable]

    @property
    def starting_comments(self) -> list[str]:
        """
        Comments that go before the move leading to this node.

        Starting comments can be set on any node, but in PGN they can only be
        told apart at the start of a variation (see
        :func:`~chess.pgn.GameNode.starts_variation()`). Elsewhere they are
        written before the move, but when the PGN is read again, they become
        :data:`~chess.pgn.GameNode.comments` of the parent node.
        """
        if self._starting_comments is None:
            self._starting_comments = []
        return self._starting_comments

    @starting_comments.setter
    def starting_comments(self, starting_comments: list[str]) -> None:
        self._starting_comments = starting_comments

    @property
    def starting_nags(self) -> set[int]:
        """
        A set of NAGs as integers, going before the move leading to this node,
        like ``$142`` (better is) in ``( $142 1... c5 )``.

        Round trips through PGN like
        :data:`~chess.pgn.ChildNode.starting_comments`: Exactly at the start of
        a variation, otherwise they become
        :data:`~chess.pgn.GameNode.nags` of the parent node.
        """
        if self._starting_nags is None:
            self._starting_nags = set()
        return self._starting_nags

    @starting_nags.setter
    def starting_nags(self, starting_nags: set[int]) -> None:
        self._starting_nags = starting_nags

    @property
    @override
    def parent(self) -> GameNode:
        """The parent node."""
        return self._parent

    @property
    @override
    def move(self) -> chess.Move:
        """The move leading to this node."""
        return self._move

    @override
    def board(self) -> chess.Board:
        stack: list[chess.Move] = []
        node: GameNode = self

        while node.move is not None and node.parent is not None:
            stack.append(node.move)
            node = node.parent

        board = node.game().board()

        while stack:
            board.push(stack.pop())

        return board

    @override
    def ply(self) -> int:
        ply = 0
        node: GameNode = self
        while node.parent is not None:
            ply += 1
            node = node.parent
        return node.game().ply() + ply

    def san(self) -> str:
        """
        Gets the standard algebraic notation of the move leading to this node.
        See :func:`chess.Board.san()`.

        Do not call this on the root node.

        Complexity is `O(n)`.
        """
        return self.parent.board().san(self.move)

    def uci(self, *, chess960: bool | None = None) -> str:
        """
        Gets the UCI notation of the move leading to this node.
        See :func:`chess.Board.uci()`.

        Do not call this on the root node.

        Complexity is `O(n)`.
        """
        return self.parent.board().uci(self.move, chess960=chess960)

    @override
    def end(self) -> ChildNode:
        """
        Follows the main variation to the end and returns the last node.

        Complexity is `O(n)`.
        """
        return typing.cast(ChildNode, super().end())

    def _accept_node(self, parent_board: chess.Board, visitor: BaseVisitor[ResultT]) -> None:
        if self._starting_comments:
            visitor.visit_comment(self._starting_comments)

        if self._starting_nags:
            for nag in sorted(self._starting_nags):
                visitor.visit_nag(nag)

        visitor.visit_move(parent_board, self.move)

        parent_board.push(self.move)
        visitor.visit_board(parent_board)
        parent_board.pop()

        if self._nags:
            for nag in sorted(self._nags):
                visitor.visit_nag(nag)

        if self._comments:
            visitor.visit_comment(self._comments)

    def _accept(self, parent_board: chess.Board, visitor: BaseVisitor[ResultT], *, sidelines: bool = True) -> None:
        stack = [_AcceptFrame(self, sidelines=sidelines)]

        while stack:
            top = stack[-1]

            if top.in_variation:
                top.in_variation = False
                visitor.end_variation()

            if top.state == "pre":
                top.node._accept_node(parent_board, visitor)
                top.state = "variations"
            elif top.state == "variations":
                try:
                    variation = next(top.variations)
                except StopIteration:
                    parent_board.push(top.node.move)
                    if top.node.variations:
                        stack.append(_AcceptFrame(top.node.variations[0], is_variation=top.is_variation, sidelines=True))
                    top.state = "post"
                else:
                    if visitor.begin_variation() is not SKIP:
                        stack.append(_AcceptFrame(variation, sidelines=False, is_variation=True))
                    top.in_variation = True
            elif top.state == "post":
                # Leave the mainline on the board, so that visitors can keep the
                # final position, like when parsing.
                if top.is_variation:
                    parent_board.pop()
                top.state = "end"
            else:
                stack.pop()

    @override
    def accept(self, visitor: BaseVisitor[ResultT]) -> ResultT:
        self._accept(self.parent.board(), visitor, sidelines=False)
        return visitor.result()

    def __repr__(self) -> str:
        try:
            parent_board = self.parent.board()
        except ValueError:
            return f"<{type(self).__name__} at {id(self):#x} (dangling: {self.move})>"
        else:
            return "<{} at {:#x} ({}{} {} ...)>".format(
                type(self).__name__, id(self), parent_board.fullmove_number, "." if parent_board.turn == chess.WHITE else "...", parent_board.san(self.move)
            )


GameT = TypeVar("GameT", bound="Game")


class Game(GameNode):
    """
    The root node of a game with extra information such as headers and the
    starting position. Extends :class:`~chess.pgn.GameNode`.
    """

    headers: Headers
    """
    A mapping of headers. By default, the following 7 headers are provided
    (Seven Tag Roster):

    >>> import chess.pgn
    >>>
    >>> game = chess.pgn.Game()
    >>> game.headers
    Headers(Event='?', Site='?', Date='????.??.??', Round='?', White='?', Black='?', Result='*')
    """

    errors: list[Exception]
    """
    A list of errors (such as illegal or ambiguous moves) encountered while
    parsing the game.
    """

    def __init__(self, headers: Mapping[str, str] | Iterable[tuple[str, str]] | None = None) -> None:
        super().__init__()
        self.headers = Headers(headers)
        self.errors = []

    @property
    @override
    def parent(self) -> None:
        return None

    @property
    @override
    def move(self) -> None:
        return None

    @override
    def board(self) -> chess.Board:
        return self.headers.board()

    @override
    def ply(self) -> int:
        # Optimization: Parse FEN only for custom starting positions.
        return self.board().ply() if "FEN" in self.headers else 0

    def setup(self, board: chess.Board | str) -> None:
        """
        Sets up a specific starting position. This sets (or resets) the
        ``FEN``, ``SetUp``, and ``Variant`` header tags.
        """
        try:
            fen = board.fen()  # type: ignore
            setup = typing.cast(chess.Board, board)
        except AttributeError:
            setup = chess.Board(board)  # type: ignore
            setup.chess960 = setup.has_chess960_castling_rights()
            fen = setup.fen()

        if fen == type(setup).starting_fen:
            self.headers.pop("FEN", None)
            self.headers.pop("SetUp", None)
        else:
            self.headers["FEN"] = fen
            self.headers["SetUp"] = "1"

        if type(setup).aliases[0] == "Standard" and setup.chess960:
            self.headers["Variant"] = "Chess960"
        elif type(setup).aliases[0] != "Standard":
            self.headers["Variant"] = type(setup).aliases[0]
            self.headers["FEN"] = fen
        else:
            self.headers.pop("Variant", None)

    @override
    def accept(self, visitor: BaseVisitor[ResultT]) -> ResultT:
        """
        Traverses the game in PGN order using the given *visitor*. Returns
        the *visitor* result.
        """
        if visitor.begin_game() is not SKIP:
            visitor.begin_headers()
            for tagname, tagvalue in self.headers.items():
                visitor.visit_header(tagname, tagvalue)
            if visitor.end_headers() is not SKIP:
                board = self.board()
                visitor.visit_board(board)

                if self._nags:
                    for nag in sorted(self._nags):
                        visitor.visit_nag(nag)

                if self._comments:
                    visitor.visit_comment(self._comments)

                if self.variations:
                    self.variations[0]._accept(board, visitor)

                visitor.visit_result(self.headers.get("Result", "*"))

        visitor.end_game()
        return visitor.result()

    def time_control(self) -> TimeControl | None:
        """
        Parses the ``TimeControl`` header of the game.

        Returns ``None`` if the time control is unknown, i.e., the header
        is missing, empty, or ``?``.

        :raises: :exc:`ValueError` if the header is invalid.
        """
        time_control_header = self.headers.get("TimeControl", "")
        if time_control_header in ["", "?"]:
            return None
        return TimeControl.from_pgn(time_control_header)

    def set_time_control(self, time_control: TimeControl | None) -> None:
        """
        Sets the ``TimeControl`` header of the game, or ``?`` if the time
        control is ``None`` (unknown).

        :raises: :exc:`ValueError` if the time control cannot be represented
            in PGN. See :func:`TimeControl.pgn() <chess.pgn.TimeControl.pgn>`.
        """
        self.headers["TimeControl"] = "?" if time_control is None else time_control.pgn()

    @classmethod
    def from_board(cls, board: chess.Board) -> Self:
        """Creates a game from the move stack of a :class:`~chess.Board()`."""
        # Setup the initial position.
        game = cls()
        game.setup(board.root())
        node: GameNode = game

        # Replay all moves.
        for move in board.move_stack:
            node = node.add_variation(move)

        game.headers["Result"] = board.result()
        return game

    @classmethod
    def without_tag_roster(cls) -> Self:
        """Creates an empty game without the default Seven Tag Roster."""
        return cls(headers={})

    @classmethod
    def builder(cls) -> GameBuilder[Self]:
        return GameBuilder(Game=cls)

    def __repr__(self) -> str:
        return "<{} at {:#x} ({!r} vs. {!r}, {!r} at {!r}{})>".format(
            type(self).__name__,
            id(self),
            self.headers.get("White", "?"),
            self.headers.get("Black", "?"),
            self.headers.get("Date", "????.??.??"),
            self.headers.get("Site", "?"),
            f", {len(self.errors)} errors" if self.errors else "",
        )


HeadersT = TypeVar("HeadersT", bound="Headers")


class Headers(MutableMapping[str, str]):
    def __init__(self, data: Mapping[str, str] | Iterable[tuple[str, str]] | None = None, **kwargs: str) -> None:
        self._tag_roster: dict[str, str] = {}
        self._others: dict[str, str] = {}

        if data is None:
            data = {"Event": "?", "Site": "?", "Date": "????.??.??", "Round": "?", "White": "?", "Black": "?", "Result": "*"}

        self.update(data, **kwargs)

    def is_chess960(self) -> bool:
        return self.get("Variant", "").lower() in [
            "chess960",
            "chess 960",
            "fischerandom",  # Cute Chess
            "fischerrandom",
            "fischer random",
        ]

    def is_wild(self) -> bool:
        # http://www.freechess.org/Help/HelpFiles/wild.html
        return self.get("Variant", "").lower() in ["wild/0", "wild/1", "wild/2", "wild/3", "wild/4", "wild/5", "wild/6", "wild/7", "wild/8", "wild/8a"]

    def variant(self) -> type[chess.Board]:
        if "Variant" not in self or self.is_chess960() or self.is_wild():
            return chess.Board
        else:
            from chess.variant import find_variant

            return find_variant(self["Variant"])

    def board(self) -> chess.Board:
        VariantBoard = self.variant()
        fen = self.get("FEN", VariantBoard.starting_fen)
        board = VariantBoard(fen, chess960=self.is_chess960())
        board.chess960 = board.chess960 or board.has_chess960_castling_rights()
        return board

    def __setitem__(self, key: str, value: str) -> None:
        if key not in TAG_ROSTER and not _TAG_NAME_REGEX.match(key):
            raise ValueError(f"invalid pgn header tag: {key!r}")
        if "\n" in value or "\r" in value:
            raise ValueError(f"line break in pgn header {key}: {value!r}")
        if key in TAG_ROSTER:
            self._tag_roster[key] = value
        else:
            self._others[key] = value

    def __getitem__(self, key: str) -> str:
        return self._tag_roster[key] if key in TAG_ROSTER else self._others[key]

    def __delitem__(self, key: str) -> None:
        if key in TAG_ROSTER:
            del self._tag_roster[key]
        else:
            del self._others[key]

    def __iter__(self) -> Iterator[str]:
        for key in TAG_ROSTER:
            if key in self._tag_roster:
                yield key

        yield from self._others

    def __len__(self) -> int:
        return len(self._tag_roster) + len(self._others)

    def copy(self) -> Self:
        return type(self)(self)

    def __copy__(self) -> Self:
        return self.copy()

    def __repr__(self) -> str:
        return "{}({})".format(type(self).__name__, ", ".join("{}={!r}".format(key, value) for key, value in self.items()))

    @classmethod
    def builder(cls) -> HeadersBuilder[Self]:
        return HeadersBuilder(Headers=cls)


MainlineMapT = TypeVar("MainlineMapT")


class Mainline(Generic[MainlineMapT]):
    def __init__(self, start: GameNode, f: Callable[[ChildNode], MainlineMapT]) -> None:
        self.start = start
        self.f = f

    def __bool__(self) -> bool:
        return bool(self.start.variations)

    def __iter__(self) -> Iterator[MainlineMapT]:
        node = self.start
        while node.variations:
            node = node.variations[0]
            yield self.f(node)

    def __reversed__(self) -> Iterator[MainlineMapT]:
        node = self.start.end()
        while node.parent and node != self.start:
            yield self.f(typing.cast(ChildNode, node))
            node = node.parent

    def accept(self, visitor: BaseVisitor[ResultT]) -> ResultT:
        node = self.start
        board = self.start.board()
        while node.variations:
            node = node.variations[0]
            node._accept_node(board, visitor)
            board.push(node.move)
        return visitor.result()

    def __str__(self) -> str:
        return self.accept(StringExporter(columns=None))

    def __repr__(self) -> str:
        return f"<Mainline at {id(self):#x} ({self.accept(StringExporter(columns=None, comments=False))})>"


class BaseVisitor(abc.ABC, Generic[ResultT]):
    """
    Base class for visitors.

    Use with :func:`chess.pgn.Game.accept()` or
    :func:`chess.pgn.GameNode.accept()` or :func:`chess.pgn.read_game()`.

    The methods are called in PGN order.
    """

    def begin_game(self) -> SkipType | None:
        """Called at the start of a game."""
        pass

    def begin_headers(self) -> Headers | None:
        """Called before visiting game headers."""
        pass

    def visit_header(self, tagname: str, tagvalue: str) -> None:
        """Called for each game header."""
        pass

    def end_headers(self) -> SkipType | None:
        """Called after visiting game headers."""
        pass

    def begin_parse_san(self, board: chess.Board, san: str) -> SkipType | None:
        """
        When the visitor is used by a parser, this is called at the start of
        each standard algebraic notation detailing a move.
        """
        pass

    def visit_move(self, board: chess.Board, move: chess.Move) -> None:
        """
        Called for each move.

        *board* is the board state before the move. The board state must be
        restored before the traversal continues.
        """
        pass

    def visit_board(self, board: chess.Board) -> None:
        """
        Called for the starting position of the game and after each move.

        The board state must be restored before the traversal continues.
        """
        pass

    def visit_comment(self, comment: list[str]) -> None:
        """Called for each comment."""
        pass

    def visit_nag(self, nag: int) -> None:
        """Called for each NAG."""
        pass

    def begin_variation(self) -> SkipType | None:
        """
        Called at the start of a new variation. It is not called for the
        mainline of the game.
        """
        pass

    def end_variation(self) -> None:
        """Concludes a variation."""
        pass

    def visit_result(self, result: str) -> None:
        """
        Called at the end of a game with the value from the ``Result`` header.
        """
        pass

    def end_game(self) -> None:
        """Called at the end of a game."""
        pass

    @abc.abstractmethod
    def result(self) -> ResultT:
        """Called to get the result of the visitor."""

    def handle_error(self, error: Exception) -> None:
        """Called for encountered errors. Defaults to raising an exception."""
        raise error


@dataclasses.dataclass
class _GameBuilderFrame:
    node: GameNode
    starting_comments: list[str] = dataclasses.field(default_factory=list)
    starting_nags: set[int] = dataclasses.field(default_factory=set)
    in_variation: bool = False

    def add_comments(self, comments: list[str]) -> None:
        self.node.comments.extend(comments)
        self.node.comments = list(filter(None, self.node.comments))

    def at_variation_start(self) -> bool:
        # Comments and NAGs at the start of a variation go before its first
        # move. Otherwise, they go behind the current move, or to the root
        # node if they occur before any move of the game.
        return not self.in_variation and not (self.node.parent is None and self.node.is_end())


class GameBuilder(BaseVisitor[GameT]):
    """
    Creates a game model. Default visitor for :func:`~chess.pgn.read_game()`.
    """

    @typing.overload
    def __init__(self: GameBuilder[Game]) -> None: ...
    @typing.overload
    def __init__(self, *, Game: type[GameT]) -> None: ...
    def __init__(self, *, Game: Any = Game) -> None:
        self.Game = Game

    @override
    def begin_game(self) -> None:
        self.game: GameT = self.Game()
        self.variation_stack: list[_GameBuilderFrame] = [_GameBuilderFrame(self.game)]

    @override
    def begin_headers(self) -> Headers:
        return self.game.headers

    @override
    def visit_header(self, tagname: str, tagvalue: str) -> None:
        self.game.headers[tagname] = tagvalue

    @override
    def visit_nag(self, nag: int) -> None:
        frame = self.variation_stack[-1]
        if frame.at_variation_start():
            frame.starting_nags.add(nag)
        else:
            frame.node.nags.add(nag)

    @override
    def begin_variation(self) -> None:
        parent = self.variation_stack[-1].node.parent
        assert parent is not None, "begin_variation called, but root node on top of stack"
        self.variation_stack.append(_GameBuilderFrame(parent))

    @override
    def end_variation(self) -> None:
        frame = self.variation_stack.pop()
        if frame.starting_comments:
            # The variation contained no move that its starting comments
            # could be attached to. Keep them as comments of the move
            # that the variation is an alternative to.
            self.variation_stack[-1].add_comments(frame.starting_comments)
        if frame.starting_nags:
            # Likewise for starting NAGs.
            self.variation_stack[-1].node.nags.update(frame.starting_nags)

    @override
    def visit_result(self, result: str) -> None:
        if self.game.headers.get("Result", "*") == "*":
            self.game.headers["Result"] = result

    @override
    def visit_comment(self, comment: str | list[str]) -> None:
        comments = _standardize_comments(comment)
        frame = self.variation_stack[-1]
        if frame.at_variation_start():
            frame.starting_comments.extend(comments)
            frame.starting_comments = list(filter(None, frame.starting_comments))
        else:
            frame.add_comments(comments)

    @override
    def visit_move(self, board: chess.Board, move: chess.Move) -> None:
        frame = self.variation_stack[-1]
        frame.node = frame.node.add_variation(move)
        if frame.starting_comments:
            frame.node.starting_comments = frame.starting_comments
            frame.starting_comments = []
        if frame.starting_nags:
            frame.node.starting_nags = frame.starting_nags
            frame.starting_nags = set()
        frame.in_variation = True

    @override
    def handle_error(self, error: Exception) -> None:
        """
        Populates :data:`chess.pgn.Game.errors` with encountered errors and
        logs them.

        You can silence the log and handle errors yourself after parsing:

        >>> import chess.pgn
        >>> import logging
        >>>
        >>> logging.getLogger("chess.pgn").setLevel(logging.CRITICAL)
        >>>
        >>> pgn = open("data/pgn/kasparov-deep-blue-1997.pgn")
        >>>
        >>> game = chess.pgn.read_game(pgn)
        >>> game.errors  # List of exceptions
        []

        You can also override this method to hook into error handling:

        >>> import chess.pgn
        >>>
        >>> class MyGameBuilder(chess.pgn.GameBuilder):
        ...     def handle_error(self, error: Exception) -> None:
        ...         pass  # Ignore error
        >>>
        >>> pgn = open("data/pgn/kasparov-deep-blue-1997.pgn")
        >>>
        >>> game = chess.pgn.read_game(pgn, Visitor=MyGameBuilder)
        """
        LOGGER.error("%s while parsing %r", error, self.game)
        self.game.errors.append(error)

    @override
    def result(self) -> GameT:
        """
        Returns the visited :class:`~chess.pgn.Game()`.
        """
        return self.game


class HeadersBuilder(BaseVisitor[HeadersT]):
    """Collects headers into a dictionary."""

    @typing.overload
    def __init__(self: HeadersBuilder[Headers]) -> None: ...
    @typing.overload
    def __init__(self, *, Headers: type[HeadersT]) -> None: ...
    def __init__(self, *, Headers: Any = Headers) -> None:
        self.Headers = Headers

    @override
    def begin_headers(self) -> HeadersT:
        self.headers: HeadersT = self.Headers({})
        return self.headers

    @override
    def visit_header(self, tagname: str, tagvalue: str) -> None:
        self.headers[tagname] = tagvalue

    @override
    def end_headers(self) -> SkipType:
        return SKIP

    @override
    def result(self) -> HeadersT:
        return self.headers


class BoardBuilder(BaseVisitor[chess.Board]):
    """
    Returns the final position of the game. The mainline of the game is
    on the move stack.
    """

    @override
    def begin_game(self) -> None:
        self.skip_variation_depth: int = 0

    @override
    def begin_variation(self) -> SkipType:
        self.skip_variation_depth += 1
        return SKIP

    @override
    def end_variation(self) -> None:
        self.skip_variation_depth = max(self.skip_variation_depth - 1, 0)

    @override
    def visit_board(self, board: chess.Board) -> None:
        if not self.skip_variation_depth:
            self.board = board

    @override
    def result(self) -> chess.Board:
        return self.board


class SkipVisitor(BaseVisitor[Literal[True]]):
    """Skips a game."""

    @override
    def begin_game(self) -> SkipType:
        return SKIP

    @override
    def end_headers(self) -> SkipType:
        return SKIP

    @override
    def begin_variation(self) -> SkipType:
        return SKIP

    @override
    def result(self) -> Literal[True]:
        return True


class StringExporterMixin:
    def __init__(self, *, columns: int | None = 80, headers: bool = True, comments: bool = True, variations: bool = True):
        self.columns = columns
        self.headers = headers
        self.comments = comments
        self.variations = variations

        self.found_headers: bool = False

        self.force_movenumber: bool = True

        self.lines: list[str] = []
        self.current_line: str = ""
        self.variation_depth: int = 0

    def flush_current_line(self) -> None:
        if self.current_line:
            self.lines.append(self.current_line.rstrip())
        self.current_line = ""

    def write_token(self, token: str) -> None:
        if self.columns is not None and self.columns - len(self.current_line) < len(token):
            self.flush_current_line()
        self.current_line += token

    def write_line(self, line: str = "") -> None:
        self.flush_current_line()
        self.lines.append(line.rstrip())

    def end_game(self) -> None:
        self.write_line()
        self.force_movenumber = True

    def begin_headers(self) -> None:
        self.found_headers = False

    def visit_header(self, tagname: str, tagvalue: str) -> None:
        if self.headers:
            self.found_headers = True
            escaped_tagvalue = tagvalue.replace("\\", "\\\\").replace('"', '\\"')
            self.write_line(f'[{tagname} "{escaped_tagvalue}"]')

    def end_headers(self) -> None:
        if self.found_headers:
            self.write_line()

    def begin_variation(self) -> SkipType | None:
        self.variation_depth += 1

        if self.variations:
            self.write_token("( ")
            self.force_movenumber = True
            return None
        else:
            return SKIP

    def end_variation(self) -> None:
        self.variation_depth -= 1

        if self.variations:
            self.write_token(") ")
            self.force_movenumber = True

    def visit_comment(self, comment: str | list[str]) -> None:
        if self.comments and (self.variations or not self.variation_depth):

            def pgn_format(comments: list[str]) -> str:
                edit = map(lambda s: s.replace("{", "").replace("}", ""), comments)
                return " ".join(f"{{ {comment} }}" for comment in edit if comment)

            comments = _standardize_comments(comment)
            self.write_token(pgn_format(comments) + " ")
            self.force_movenumber = True

    def visit_nag(self, nag: int) -> None:
        if self.comments and (self.variations or not self.variation_depth):
            self.write_token("$" + str(nag) + " ")

    def visit_move(self, board: chess.Board, move: chess.Move) -> None:
        if self.variations or not self.variation_depth:
            # Write the move number.
            if board.turn == chess.WHITE:
                self.write_token(str(board.fullmove_number) + ". ")
            elif self.force_movenumber:
                self.write_token(str(board.fullmove_number) + "... ")

            # Write the SAN.
            self.write_token(board.san(move) + " ")

            self.force_movenumber = False

    def visit_result(self, result: str) -> None:
        self.write_token(result + " ")


class StringExporter(StringExporterMixin, BaseVisitor[str]):
    """
    Allows exporting a game as a string.

    >>> import chess.pgn
    >>>
    >>> game = chess.pgn.Game()
    >>>
    >>> exporter = chess.pgn.StringExporter(headers=True, variations=True, comments=True)
    >>> pgn_string = game.accept(exporter)

    Only *columns* characters are written per line. If *columns* is ``None``,
    then the entire movetext will be on a single line. This does not affect
    header tags and comments.

    There will be no newline characters at the end of the string.
    """

    @override
    def result(self) -> str:
        if self.current_line:
            return "\n".join(itertools.chain(self.lines, [self.current_line.rstrip()])).rstrip()
        else:
            return "\n".join(self.lines).rstrip()

    def __str__(self) -> str:
        return self.result()


class FileExporter(StringExporterMixin, BaseVisitor[int]):
    """
    Acts like a :class:`~chess.pgn.StringExporter`, but games are written
    directly into a text file.

    There will always be a blank line after each game. Handling encodings is up
    to the caller.

    >>> import chess.pgn
    >>>
    >>> game = chess.pgn.Game()
    >>>
    >>> new_pgn = open("/dev/null", "w", encoding="utf-8")
    >>> exporter = chess.pgn.FileExporter(new_pgn)
    >>> game.accept(exporter)  # Number of characters written
    96
    """

    def __init__(self, handle: TextIO, *, columns: int | None = 80, headers: bool = True, comments: bool = True, variations: bool = True):
        super().__init__(columns=columns, headers=headers, comments=comments, variations=variations)
        self.handle = handle

    @override
    def begin_game(self) -> None:
        self.written: int = 0
        super().begin_game()

    def flush_current_line(self) -> None:
        if self.current_line:
            self.written += self.handle.write(self.current_line.rstrip())
            self.written += self.handle.write("\n")
        self.current_line = ""

    def write_line(self, line: str = "") -> None:
        self.flush_current_line()
        self.written += self.handle.write(line.rstrip())
        self.written += self.handle.write("\n")

    @override
    def result(self) -> int:
        return self.written

    def __repr__(self) -> str:
        return f"<FileExporter at {id(self):#x}>"

    def __str__(self) -> str:
        return self.__repr__()


@typing.overload
def read_game(handle: TextIO) -> Game | None: ...
@typing.overload
def read_game(handle: TextIO, *, Visitor: Callable[[], BaseVisitor[ResultT]]) -> ResultT | None: ...
def read_game(handle: TextIO, *, Visitor: Any = GameBuilder) -> Any:
    """
    Reads a game from a file opened in text mode.

    >>> import chess.pgn
    >>>
    >>> pgn = open("data/pgn/kasparov-deep-blue-1997.pgn")
    >>>
    >>> first_game = chess.pgn.read_game(pgn)
    >>> second_game = chess.pgn.read_game(pgn)
    >>>
    >>> first_game.headers["Event"]
    'IBM Man-Machine, New York USA'
    >>>
    >>> # Iterate through all moves and play them on a board.
    >>> board = first_game.board()
    >>> for move in first_game.mainline_moves():
    ...     board.push(move)
    ...
    >>> board
    Board('4r3/6P1/2p2P1k/1p6/pP2p1R1/P1B5/2P2K2/3r4 b - - 0 45')

    By using text mode, the parser does not need to handle encodings. It is the
    caller's responsibility to open the file with the correct encoding.
    PGN files are usually ASCII or UTF-8 encoded, sometimes with BOM (which
    this parser automatically ignores). See :func:`open` for options to
    deal with encoding errors.

    >>> pgn = open("data/pgn/kasparov-deep-blue-1997.pgn", encoding="utf-8")

    Use :class:`~io.StringIO` to parse games from a string.

    >>> import io
    >>>
    >>> pgn = io.StringIO("1. e4 e5 2. Nf3 *")
    >>> game = chess.pgn.read_game(pgn)

    The end of a game is determined by a completely blank line or the end of
    the file. (Of course, blank lines in comments are possible).

    According to the PGN standard, at least the usual seven header tags are
    required for a valid game. This parser also handles games without any
    headers just fine.

    The parser is relatively forgiving when it comes to errors. It skips over
    tokens it can not parse. By default, any exceptions are logged and
    collected in :data:`Game.errors <chess.pgn.Game.errors>`. This behavior can
    be :func:`overridden <chess.pgn.GameBuilder.handle_error>`.

    Returns the parsed game or ``None`` if the end of file is reached.
    """
    visitor = Visitor()

    found_game = False
    skipping_game = False
    managed_headers: Headers | None = None
    unmanaged_headers: Headers | None = None
    board_stack: list[chess.Board] = []

    # Ignore leading empty lines and comments.
    line = handle.readline().lstrip("\ufeff")
    while line.isspace() or line.startswith("%") or line.startswith(";"):
        line = handle.readline()

    # Parse game headers.
    consecutive_empty_lines = 0
    while line:
        # Ignore comments.
        if line.startswith("%") or line.startswith(";"):
            line = handle.readline()
            continue

        # Ignore up to one consecutive empty line between headers.
        if consecutive_empty_lines < 1 and line.isspace():
            consecutive_empty_lines += 1
            line = handle.readline()
            continue

        # First token of the game.
        if not found_game:
            found_game = True
            skipping_game = visitor.begin_game() is SKIP
            if not skipping_game:
                managed_headers = visitor.begin_headers()
                if not isinstance(managed_headers, Headers):
                    unmanaged_headers = Headers({})

        stripped = line.lstrip()
        if not stripped.startswith("["):
            break

        consecutive_empty_lines = 0

        if not skipping_game:
            # Stop at invalid or malformed headers, ignoring the rest of the line.
            pos = 0
            while tag_match := _TAG_REGEX.match(stripped, pos):
                tagvalue = tag_match.group(2)
                if "\\" in tagvalue:
                    tagvalue = _TAG_UNESCAPE_REGEX.sub(r"\1", tagvalue)
                visitor.visit_header(tag_match.group(1), tagvalue)
                if unmanaged_headers is not None:
                    unmanaged_headers[tag_match.group(1)] = tagvalue
                pos = tag_match.end()

        line = handle.readline()

    if not found_game:
        return None

    if not skipping_game:
        skipping_game = visitor.end_headers() is SKIP

    if not skipping_game:
        # Chess variant.
        headers = managed_headers if unmanaged_headers is None else unmanaged_headers
        assert headers is not None, "got neither managed nor unmanaged headers"
        try:
            VariantBoard = headers.variant()
        except ValueError as error:
            visitor.handle_error(error)
            VariantBoard = chess.Board

        # Initial position.
        fen = headers.get("FEN", VariantBoard.starting_fen)
        try:
            board = VariantBoard(fen, chess960=headers.is_chess960())
        except ValueError as error:
            visitor.handle_error(error)
            skipping_game = True
        else:
            board.chess960 = board.chess960 or board.has_chess960_castling_rights()
            board_stack = [board]
            visitor.visit_board(board)

    # Fast path: Skip entire game.
    if skipping_game:
        in_comment = False

        while line:
            if not in_comment:
                if line.isspace():
                    break
                elif line.startswith("%"):
                    line = handle.readline()
                    continue

            for match in _SKIP_MOVETEXT_REGEX.finditer(line):
                token = match.group(0)
                if token == "{":
                    in_comment = True
                elif not in_comment and token == ";":
                    break
                elif token == "}":
                    in_comment = False

            line = handle.readline()

        visitor.end_game()
        return visitor.result()

    # Parse movetext.
    skip_variation_depth = 0
    skip_after_error = False
    fresh_line = True
    while line:
        if fresh_line:
            # Ignore comments.
            if line.startswith("%") or line.startswith(";"):
                line = handle.readline()
                continue
            # An empty line means the end of a game.
            if line.isspace():
                visitor.end_game()
                return visitor.result()
        fresh_line = True

        for match in _MOVETEXT_REGEX.finditer(line):
            token = match.group(0)
            token_type = match.lastgroup

            if token_type == "comment":
                comment = token[2 if token.startswith("{ ") else 1 :]
                if comment.endswith("}"):
                    comment = comment[:-1].removesuffix(" ")
                else:
                    # The comment spans multiple lines. Consume until its end.
                    comment_lines = [comment]
                    line = handle.readline()
                    while line and "}" not in line:
                        comment_lines.append(line)
                        line = handle.readline()

                    if line:
                        close_index = line.find("}")
                        comment_lines.append(line[:close_index].removesuffix(" "))
                        line = line[close_index + 1 :]

                    comment = "".join(comment_lines)

                    # Continue with the rest of the current line.
                    fresh_line = False

                if not skip_variation_depth:
                    visitor.visit_comment(comment)

                if not fresh_line:
                    break
            elif token_type == "begin_variation":
                if skip_variation_depth:
                    skip_variation_depth += 1
                elif board_stack[-1].move_stack:
                    if visitor.begin_variation() is SKIP:
                        skip_variation_depth = 1
                        skip_after_error = False
                    else:
                        board = board_stack[-1].copy()
                        board.pop()
                        board_stack.append(board)
            elif token_type == "end_variation":
                if skip_variation_depth == 1:
                    # After an error in the mainline, ignore the unmatched
                    # closing bracket and keep skipping.
                    if not skip_after_error or len(board_stack) > 1:
                        skip_variation_depth = 0
                        visitor.end_variation()
                        if skip_after_error:
                            board_stack.pop()
                elif skip_variation_depth:
                    skip_variation_depth -= 1
                elif len(board_stack) > 1:
                    visitor.end_variation()
                    board_stack.pop()
            elif token_type == "result" and len(board_stack) == 1 and (not skip_variation_depth or (skip_after_error and skip_variation_depth == 1)):
                visitor.visit_result(token)
            elif skip_variation_depth:
                continue
            elif token_type == "san" or token_type == "result":
                # Parse SAN tokens. Result tokens are not valid in variations
                # and will be reported as invalid SAN.
                if visitor.begin_parse_san(board_stack[-1], token) is not SKIP:
                    try:
                        move = board_stack[-1].parse_san(token)
                    except ValueError as error:
                        visitor.handle_error(error)
                        skip_variation_depth = 1
                        skip_after_error = True
                    else:
                        visitor.visit_move(board_stack[-1], move)
                        board_stack[-1].push(move)
                visitor.visit_board(board_stack[-1])
            elif token_type == "rest_of_line_comment":
                break
            elif token_type == "nag":
                visitor.visit_nag(int(token[1:]))
            else:
                visitor.visit_nag(_SUFFIX_ANNOTATION_NAGS[token])

        if fresh_line:
            line = handle.readline()

    visitor.end_game()
    return visitor.result()


def read_headers(handle: TextIO) -> Headers | None:
    """
    Reads game headers from a PGN file opened in text mode. Skips the rest of
    the game.

    Since actually parsing many games from a big file is relatively expensive,
    this is a better way to look only for specific games and then seek and
    parse them later.

    This example scans for the first game with Kasparov as the white player.

    >>> import chess.pgn
    >>>
    >>> pgn = open("data/pgn/kasparov-deep-blue-1997.pgn")
    >>>
    >>> kasparov_offsets = []
    >>>
    >>> while True:
    ...     offset = pgn.tell()
    ...
    ...     headers = chess.pgn.read_headers(pgn)
    ...     if headers is None:
    ...         break
    ...
    ...     if "Kasparov" in headers.get("White", "?"):
    ...         kasparov_offsets.append(offset)

    Then it can later be seeked and parsed.

    >>> for offset in kasparov_offsets:
    ...     pgn.seek(offset)
    ...     chess.pgn.read_game(pgn)  # doctest: +ELLIPSIS
    0
    <Game at ... ('Garry Kasparov' vs. 'Deep Blue (Computer)', '1997.??.??' at '01')>
    1436
    <Game at ... ('Garry Kasparov' vs. 'Deep Blue (Computer)', '1997.??.??' at '03')>
    3067
    <Game at ... ('Garry Kasparov' vs. 'Deep Blue (Computer)', '1997.??.??' at '05')>
    """
    return read_game(handle, Visitor=HeadersBuilder)


def skip_game(handle: TextIO) -> bool:
    """
    Skips a game. Returns ``True`` if a game was found and skipped.
    """
    return bool(read_game(handle, Visitor=SkipVisitor))
