"""Seeded Monte Carlo MULTIWAY equity estimation (durable spec).

Public import path: consumers import ``poker.equity.multiway`` directly.
There is deliberately NO re-export in ``poker/equity/__init__.py`` — that
package module is outside this task's frozen publication surface, so the
fully qualified module path above is the stable public import for this
feature. The publication surface is exactly this module plus
``tests/equity/test_multiway.py``; ``poker.equity.exact`` and
``poker.equity.monte_carlo`` are untouched and this module deliberately
does NOT import either of them (independence pin: coupling to the heads-up
engines exists only in the tests, via the AC-3a parity tripwire).

Semantics are frozen by the committed planner handoff for
POKER-EQUITY-MULTI-001; the committed test-designer handoff is the test
specification and ``tests/equity/test_multiway.py`` pins every behavior
below with in-test oracles only.

v1.0.0 scope
------------
Sampled (statistical) multiway equity of one hero and ``k >= 1`` weighted
:class:`poker.range.model.Range` opponents, for board sizes 0 (preflop),
3 (flop), 4 (turn) and 5 (river), in both modes:

- fixed hero (``hero_cards`` a two-Card hole pair), and
- range-vs-range (``hero_cards=None`` with a required ``hero_range``; the
  hero hole combo is DRAWN FIRST from its range's live lattice).

Every share carries uncertainty; ``converged=True`` means 'the hero's
precision target was met', never a stronger claim. Deferred items (stated
here, untested absent-by-design): exact multiway enumeration by full
joint-lattice summation, CI refinement beyond the pinned per-player Wilson
interval, ``BOARD_TEXTURE`` cache keys, blocker-reporting integration, and
importance sampling with ``effective_sample_size < samples_drawn``.

Generative model (joint sequential draw order)
----------------------------------------------
One simulated deal draws all players SEQUENTIALLY, then the shared board:

1. the hero combo first — fixed (no RNG draw) or sampled from
   ``hero_range``'s live lattice;
2. then the opponents j = 1..k in INPUT order, each drawn from range j's
   base live lattice restricted to the combos whose cards are disjoint
   from the hero, the board, the dead cards and every previously drawn
   opponent combo, with weights renormalized over the remaining live mass
   (legal joint holdings per docs/specs/POKER_MATH_SPEC.md L83: opponent
   hands are conditionally sampled, never independent marginal draws that
   could share cards);
3. then the shared runout of ``5 - len(board)`` cards dealt uniformly
   WITHOUT replacement from the remaining live pool (a runout card can
   never share a card with any drawn hole combo);
4. each player's seven-card hand is evaluated with ``evaluate7``; the
   per-deal winning set is every player whose evaluation compares
   equal-maximum, and each winning player contributes ``1/k_win`` of the
   sample (ties split equally: the heads-up ``ties / 2`` convention is the
   ``k_win = 2`` special case of ``1/k_win``).

ACROSS deals the draws are i.i.d. WITH replacement: every deal redraws all
hole combos from the full live lattices. The pinned standard-error formula
is valid for i.i.d. deals.

Live lattice and weights
------------------------
Per call, one base lattice snapshot is built with
``poker.math.combinatorics.enumerate_starting_hands(dead_cards=known)``
where ``known = hero + board + dead_cards`` (fixed hero) or
``board + dead_cards`` (hero drawn from ``hero_range``) — strict DECK
``i < j`` order, the only lattice source. Per range, Fraction weights are
normalized over the total LIVE mass only (weights on combos touching
known cards are silently excluded; ignore-dead-weights precedent) —
deliberately not the global ``Range.normalized_weights`` denominator.
Normalized weights are converted to float once per draw into a cumulative
array over the positive-weight remaining combos (in lattice order;
zero-weight live combos are never drawable and are omitted, with a
parallel drawable-combos list so ``bisect_right`` indexes directly). The
mass-conservation invariant ``|sum(w_norm) - 1.0| <= 1e-9`` (relative)
fails closed with ``ValueError`` (documented rounding bound
``N * 2**-53`` for N weighted combos), checked once per range at call
start exactly like the heads-up engine.

Sampling algorithm and RNG contract
-----------------------------------
Per hole draw: ``index = bisect_right(cumulative, r)`` with
``r = rng.random()`` (clamped to the last index, absorbing the
``<= N * 2**-53`` shortfall below 1.0). Per runout card: successive
``rng.randrange(len(pool))`` over a swap-pop loop on the remaining pool.
The RNG is a call-local ``random.Random(seed)`` instance: no global RNG
state, no threads, no parallel reduction; negative int seeds are legal.
For a FIXED hero and k = 1 the call consumes the RNG in exactly the
heads-up engine's order (one ``rng.random()`` bisect draw, then the
runout pop loop) over a bit-identical cumulative array (same lattice,
same live-mass-only normalization, same ``float(Fraction)`` conversion,
same DECK order), so same-seed results are BIT-IDENTICAL to
``poker.equity.monte_carlo.monte_carlo_equity`` — pinned by the AC-3a
parity tripwire tests. Any RNG-order change in either module must bump
that module's version constant.

Estimators
----------
Per-player shares are deterministic SEQUENTIAL left-to-right float
accumulations of the per-deal contributions (hero accumulator first, then
opponents in input order; accumulation order is part of the
reproducibility contract; no ``math.fsum``, no parallel reorder) divided
by ``samples_drawn``; the aggregate identity ``|sum(shares) - 1.0| <=
1e-12`` holds structurally (per deal the winning set's contributions sum
to 1 in exact arithmetic; in float the aggregate identity is the pinned
``|sum(shares) - 1.0| <= 1e-12``, exact for ``k_win`` in {1, 2, 4}).
Per-player ``standard_error =
sqrt(share * (1 - share) / samples_drawn)`` — exact for ``k_win <= 2``
(the Bernoulli and heads-up tie-split cases, where
``Var(X) = x_hat * (1 - x_hat)``); for larger winning sets the SE is the
pinned conservative plug-in form (it overstates the true contribution
variance) and the Wilson interval is approximate (documented deviation;
formulas unchanged). ``z = statistics.NormalDist().inv_cdf(confidence_level)``;
each player's ``confidence_interval`` is the Wilson score interval on
that player's share — its width stays strictly positive even at share 0
or 1, so no result field presents itself as a point truth (documented
assumption statement: exact Bernoulli for k = 1, approximate interval
form for k > 2 contributions). ``effective_sample_size`` equals
``samples_drawn`` (design effect 1: weights are folded into the i.i.d.
draw distribution, no importance reweighting), with the invariant
``effective_sample_size <= samples_drawn``; the field is the explicit
contract point for future importance-sampling variants.

Early stopping and cancellation
-------------------------------
Deals run in blocks of ``min(64, remaining budget)``; both stop checks
happen at block boundaries. Convergence polls ONLY the hero share's
standard error (``converged=True`` iff ``hero_se <= target_se`` at a
block top); ``target_se=None`` always runs to ``max_samples`` with
``converged=False``. The optional ``should_cancel`` predicate is polled
cooperatively at every block top before dealing (the module spawns no
threads; the predicate must be cheap and pure); on cancel the partial
result is RETURNED with ``cancelled=True`` and ``converged=False``
(return-partial, not raise). A zero-deal cancelled result carries all
shares 0.0, all standard errors 0.0, all intervals ``(0.0, 1.0)`` (the
maximally uninformative unit interval) and ``effective_sample_size = 0``.
``samples_drawn`` never exceeds ``max_samples``.

Float and reproducibility policy
--------------------------------
Identical ``(seed, hero_cards_or_None/hero_range, board, opponent_ranges,
dead_cards, max_samples, target_se, confidence_level)`` arguments return
bit-identical results in-process (sequential float accumulation and draw
order are pinned). Bit-for-bit reproducibility of the ``random.Random``
stream is per-Python-version only and is NOT guaranteed across CPython
versions. The ``Range`` value object is never mutated (per-deal filtering
builds fresh arrays; opponents may have overlapping supports); the
lattice and draw orders are deterministic for identical inputs.

Fail-closed validation
----------------------
Mirroring the heads-up engines: strict ``type(card) is Card`` identity
for ``hero_cards`` and ``board`` items (subclasses rejected,
``TypeError``); a fixed ``hero_cards`` holds precisely two unique Cards
(``ValueError`` otherwise); ``board`` holds precisely 0, 3, 4 or 5 unique
Cards (``ValueError`` otherwise); ``dead_cards`` validation delegates to
``poker.domain.cards.assert_unique_cards`` semantics via the
``enumerate_starting_hands`` call (``isinstance``-based ``TypeError`` for
non-Card entries, ``ValueError`` for duplicates); hero, board and
``dead_cards`` must be pairwise disjoint (``ValueError``);
``opponent_ranges`` is a sequence of at least one entry, each exactly
:class:`poker.range.model.Range` (strict type identity, ``TypeError``);
``hero_range`` is required exactly when ``hero_cards`` is None and the
two are mutually exclusive (``ValueError``); zero mass on live combos
fails closed with ``ValueError('opponent range {j} has no mass on live
combos')`` for opponents (1-based j, INPUT order, first starved range
reported) and ``ValueError('hero range has no mass on live combos')``
for the hero path. ORCHESTRATOR ADJUDICATION (binding): a range whose
call-start validation passes but whose remaining live mass reaches zero
only after earlier opponents draw their combos (draw-time starvation)
ALSO fails closed at the first starved draw with the same pinned
message — no partial result is returned. Scalar parameters:
``max_samples`` a positive plain int (``bool`` rejected);
``target_se`` ``None`` or a positive real (``NaN`` rejected);
``confidence_level`` a real strictly inside ``(0, 1)``; ``seed`` ``None``
or a plain int (negative legal); ``should_cancel`` ``None`` or any
callable polled with no arguments.

Version bump rule: any change to this signature or semantics bumps
``EQUITY_MULTIWAY_VERSION`` and updates this docstring; earlier callers
are never silently reinterpreted.
"""

from __future__ import annotations

import bisect
import math
import random
import statistics
from dataclasses import dataclass
from fractions import Fraction
from typing import Callable, Sequence

from poker.cards.evaluator import compare, evaluate7
from poker.domain.cards import DECK, Card
from poker.math.combinatorics import enumerate_starting_hands
from poker.range.model import Range

__all__ = [
    "EQUITY_MULTIWAY_VERSION",
    "METHOD",
    "MultiwayEquityResult",
    "multiway_equity",
]

EQUITY_MULTIWAY_VERSION = "1.0.0"

METHOD = "multiway"

#: Deals run in blocks of this many deals (or the remaining caller budget);
#: both stop checks and the cooperative cancel poll happen at block tops.
_CHECK_BLOCK = 64

#: Relative float mass-conservation tolerance for the normalized weights
#: (documented rounding bound: N * 2**-53 over N weighted combos).
_MASS_TOLERANCE = 1e-9

#: Legal board arities: 0 = preflop, 3 = flop, 4 = turn, 5 = river.
_VALID_BOARD_SIZES = (0, 3, 4, 5)

_HERO_ZERO_MASS_MESSAGE = "hero range has no mass on live combos"


@dataclass(frozen=True)
class MultiwayEquityResult:
    """Sampled multiway equity outcome (frozen value object).

    ``shares`` is ordered ``(hero, opponents in input order)``;
    ``standard_errors``/``confidence_intervals`` are per-player tuples of
    the same length; ``converged=True`` means the hero's precision target
    was met (a statistical statement, never a stronger claim);
    ``cancelled=True`` marks a partial result returned at a cooperative
    cancel point; ``method`` is always ``'multiway'``.
    """

    shares: tuple[float, ...]
    standard_errors: tuple[float, ...]
    confidence_intervals: tuple[tuple[float, float], ...]
    confidence_level: float
    samples_drawn: int
    effective_sample_size: int
    seed: int | None
    converged: bool
    cancelled: bool
    method: str = METHOD


def _validated_hero_cards(hero: object) -> tuple[Card, Card]:
    """Strict-identity two-card hero validation (fail closed)."""
    try:
        items = list(hero)
    except TypeError:
        raise TypeError(
            f"hero_cards must be a sequence of Card objects, got "
            f"{type(hero).__name__}"
        ) from None
    if len(items) != 2:
        raise ValueError(f"hero requires exactly 2 cards, got {len(items)}")
    for card in items:
        if type(card) is not Card:
            raise TypeError(
                f"hero expects Card instances, got {type(card).__name__}"
            )
    if len({card.symbol for card in items}) != 2:
        raise ValueError("hero received duplicate cards")
    return (items[0], items[1])


def _validated_board_cards(board: object) -> tuple[Card, ...]:
    """Strict-identity board validation with the pinned arity set."""
    try:
        items = list(board)
    except TypeError:
        raise TypeError(
            f"board must be a sequence of Card objects, got "
            f"{type(board).__name__}"
        ) from None
    if len(items) not in _VALID_BOARD_SIZES:
        raise ValueError(
            "board must contain 0 (preflop), 3 (flop), 4 (turn) or 5 (river) "
            f"cards, got {len(items)}"
        )
    for card in items:
        if type(card) is not Card:
            raise TypeError(
                f"board expects Card instances, got {type(card).__name__}"
            )
    if len({card.symbol for card in items}) != len(items):
        raise ValueError("board received duplicate cards")
    return tuple(items)


def _fail_on_overlap(
    left: set, left_label: str, right: set, right_label: str
) -> None:
    """Raise ``ValueError`` when two validated card sets share any card."""
    overlap = sorted(card.symbol for card in left & right)
    if overlap:
        raise ValueError(
            f"{left_label} and {right_label} must be pairwise disjoint, "
            f"overlapping card(s): {', '.join(overlap)}"
        )


def _validated_scalar_parameters(
    max_samples: object,
    target_se: object,
    confidence_level: object,
    seed: object,
    should_cancel: object,
) -> tuple[int, float | None, float, int | None]:
    """Fail-closed validation of the scalar sampling/estimator parameters."""
    if type(max_samples) is not int:
        raise TypeError(
            f"max_samples must be a plain int, got "
            f"{type(max_samples).__name__}: {max_samples!r}"
        )
    if max_samples <= 0:
        raise ValueError(f"max_samples must be positive, got {max_samples!r}")
    if target_se is not None:
        if type(target_se) is not int and type(target_se) is not float:
            raise TypeError(
                f"target_se must be a positive real number or None, got "
                f"{type(target_se).__name__}: {target_se!r}"
            )
        if target_se <= 0:
            raise ValueError(f"target_se must be positive or None, got {target_se!r}")
        if isinstance(target_se, float) and math.isnan(target_se):
            raise ValueError("target_se must not be NaN")
    if type(confidence_level) is not int and type(confidence_level) is not float:
        raise TypeError(
            f"confidence_level must be a real number strictly inside (0, 1), "
            f"got {type(confidence_level).__name__}: {confidence_level!r}"
        )
    if not 0 < confidence_level < 1:
        raise ValueError(
            "confidence_level must be strictly inside (0, 1), "
            f"got {confidence_level!r}"
        )
    if seed is not None and type(seed) is not int:
        raise TypeError(
            f"seed must be a plain int or None, got {type(seed).__name__}: {seed!r}"
        )
    if should_cancel is not None and not callable(should_cancel):
        raise TypeError(
            f"should_cancel must be a callable or None, got "
            f"{type(should_cancel).__name__}"
        )
    return max_samples, target_se, confidence_level, seed


def _validated_opponent_ranges(opponent_ranges: object) -> tuple[Range, ...]:
    """Strict-identity sequence validation for the opponent ranges."""
    try:
        items = list(opponent_ranges)
    except TypeError:
        raise TypeError(
            "opponent_ranges must be a sequence of poker.range.model.Range "
            f"instances, got {type(opponent_ranges).__name__}"
        ) from None
    if len(items) < 1:
        raise ValueError(
            f"opponent_ranges requires at least one range, got {len(items)}"
        )
    for index, opponent_range in enumerate(items):
        if type(opponent_range) is not Range:
            raise TypeError(
                f"opponent_ranges[{index}] must be a poker.range.model.Range "
                f"instance, got {type(opponent_range).__name__}"
            )
    return tuple(items)


def _validated_range_identity(hero_range: object) -> Range:
    """Strict-identity validation for the optional hero range."""
    if type(hero_range) is not Range:
        raise TypeError(
            "hero_range must be a poker.range.model.Range instance, got "
            f"{type(hero_range).__name__}"
        )
    return hero_range


def _range_weights_state(
    rng_range: Range,
    lattice: tuple[tuple[Card, Card], ...],
    zero_mass_message: str,
) -> tuple[tuple[tuple[tuple[Card, Card], Fraction], ...], Fraction]:
    """Per-range positive-weight (combo, weight) pairs over the base lattice.

    Normalization uses the total LIVE mass only (weights on combos touching
    known cards are silently excluded; ignore-dead-weights precedent), and
    zero-weight live combos are never drawable. Mirrors the heads-up
    engine's call-start checks: fail closed on zero live mass with
    ``zero_mass_message`` and on the 1e-9 relative float
    mass-conservation invariant.
    """
    weights: list[Fraction] = []
    total_live_mass = Fraction(0)
    for combo in lattice:
        weight = rng_range.weight(combo)
        weights.append(weight)
        total_live_mass += weight
    if total_live_mass == 0:
        raise ValueError(zero_mass_message)
    running = 0.0
    for weight in weights:
        if weight == 0:
            continue
        running += float(weight / total_live_mass)
    if abs(running - 1.0) > _MASS_TOLERANCE * max(1.0, abs(running)):
        raise ValueError(
            "normalized live-combo weights fail the float mass-conservation "
            "check (|sum - 1| must be <= 1e-9 relative; documented rounding "
            f"bound N * 2**-53), got sum {running!r} over "
            f"{sum(1 for weight in weights if weight != 0)} weighted combos"
        )
    pos_pairs = tuple(
        (combo, weight)
        for combo, weight in zip(lattice, weights, strict=True)
        if weight != 0
    )
    return pos_pairs, total_live_mass


def _draw_combo(
    pos_pairs: tuple[tuple[tuple[Card, Card], Fraction], ...],
    removed: set,
    rng: random.Random,
    starved_message: str,
) -> tuple[Card, Card]:
    """Draw one hole combo conditioned on every card in ``removed``.

    Rebuilds the filtered cumulative float array over the positive-weight
    combos that avoid ``removed``, renormalized over the remaining live
    mass (bit-identical construction to the heads-up engine's array for
    the first k=1 draw), then one ``rng.random()`` bisect draw clamped to
    the last index. A range starved of remaining live mass fails closed
    with ``starved_message`` (orchestrator adjudication for draw-time
    starvation).
    """
    remaining_combos: list[tuple[Card, Card]] = []
    remaining_weights: list[Fraction] = []
    total = Fraction(0)
    for combo, weight in pos_pairs:
        if combo[0] in removed or combo[1] in removed:
            continue
        remaining_combos.append(combo)
        remaining_weights.append(weight)
        total += weight
    if total == 0:
        raise ValueError(starved_message)
    cumulative: list[float] = []
    drawable: list[tuple[Card, Card]] = []
    running = 0.0
    for combo, weight in zip(remaining_combos, remaining_weights, strict=True):
        if weight == 0:
            continue
        running += float(weight / total)
        cumulative.append(running)
        drawable.append(combo)
    index = bisect.bisect_right(cumulative, rng.random())
    if index == len(cumulative):
        index -= 1  # absorbs the <= N * 2**-53 shortfall below 1.0
    return drawable[index]


def multiway_equity(
    hero_cards_or_None: Sequence[Card] | None,
    board: Sequence[Card],
    opponent_ranges: Sequence[Range],
    dead_cards: Sequence[Card],
    *,
    hero_range: Range | None = None,
    max_samples: int,
    target_se: float | None = None,
    confidence_level: float = 0.95,
    seed: int | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> MultiwayEquityResult:
    """Seeded Monte Carlo multiway equity against weighted ranges.

    See the module docstring for the durable specification: the joint
    sequential generative model (hero first, then opponents j=1..k in
    input order conditioned on every previously drawn card, then the
    uniform without-replacement shared runout), per-player sequential
    means with ``1/k_win`` tie splitting, per-player SE/Wilson estimators,
    hero-only convergence polling in 64-deal blocks, cooperative
    cancellation with the zero-deal cancelled result, the AC-3a
    bit-parity contract with the heads-up engine, live-mass-only weight
    normalization and fail-closed validation (including draw-time
    starvation of a later opponent's range). Raises ``TypeError`` for
    non-Card items (strict identity), non-``Range`` entries, and wrongly
    typed scalar parameters; ``ValueError`` for wrong cardinality,
    duplicates, pairwise overlaps, zero mass on live combos (call start
    or first starved draw), the float mass-conservation failure and
    non-positive scalar parameters. ``converged=True`` means the hero's
    precision target was met; no result field or message claims a true
    value.
    """
    max_samples, target_se, confidence_level, seed = _validated_scalar_parameters(
        max_samples, target_se, confidence_level, seed, should_cancel
    )
    hero_cards: tuple[Card, Card] | None
    if hero_cards_or_None is None:
        if hero_range is None:
            raise ValueError(
                "hero_range is required when hero_cards is None "
                "(exactly one of hero_cards / hero_range must be given)"
            )
        hero_cards = None
        hero_range = _validated_range_identity(hero_range)
    else:
        if hero_range is not None:
            raise ValueError(
                "hero_cards and hero_range are mutually exclusive; pass "
                "exactly one of them"
            )
        hero_cards = _validated_hero_cards(hero_cards_or_None)
    board_cards = _validated_board_cards(board)
    if hero_cards is not None:
        _fail_on_overlap(set(hero_cards), "hero", set(board_cards), "board")
    opp_ranges = _validated_opponent_ranges(opponent_ranges)
    dead_items = tuple(dead_cards)
    hero_symbols = {card.symbol for card in hero_cards} if hero_cards else set()
    board_symbols = {card.symbol for card in board_cards}
    for card in dead_items:
        symbol = getattr(card, "symbol", None)
        if symbol is None:
            continue  # non-Card entries fail in the delegated validation
        if hero_symbols and symbol in hero_symbols:
            raise ValueError(f"dead card {symbol!r} overlaps the hero hand")
        if symbol in board_symbols:
            raise ValueError(f"dead card {symbol!r} overlaps the board")
    if hero_cards is not None:
        known = hero_cards + board_cards + dead_items
    else:
        known = board_cards + dead_items
    lattice = enumerate_starting_hands(dead_cards=known)

    player_count = 1 + len(opp_ranges)
    if hero_cards is None:
        hero_state = _range_weights_state(
            hero_range, lattice, _HERO_ZERO_MASS_MESSAGE
        )
    else:
        hero_state = None
    opp_states = []
    for index, opp_range in enumerate(opp_ranges, start=1):
        opp_states.append(
            _range_weights_state(
                opp_range,
                lattice,
                f"opponent range {index} has no mass on live combos",
            )
        )

    rng = random.Random(seed)
    known_set = set(known)
    base_pool = [card for card in DECK if card not in known_set]
    runout_size = 5 - len(board_cards)

    accumulators = [0.0] * player_count
    river_evaluations: dict[tuple[int, tuple[Card, Card]], object] = {}
    samples_drawn = 0
    converged = False
    cancelled = False

    while samples_drawn < max_samples:
        if should_cancel is not None and should_cancel():
            cancelled = True
            break
        block = min(_CHECK_BLOCK, max_samples - samples_drawn)
        for _ in range(block):
            removed: set = set()
            # (1) hero first: fixed (no RNG draw) or range-weighted draw.
            if hero_cards is not None:
                players = [hero_cards]
            else:
                hero_combo = _draw_combo(
                    hero_state[0], removed, rng, _HERO_ZERO_MASS_MESSAGE
                )
                players = [hero_combo]
                removed.update(hero_combo)
            # (2) opponents j=1..k in input order, each conditioned on all
            # previously drawn cards (legal joint holdings).
            for j, opp_state in enumerate(opp_states, start=1):
                combo = _draw_combo(
                    opp_state[0],
                    removed,
                    rng,
                    f"opponent range {j} has no mass on live combos",
                )
                players.append(combo)
                removed.update(combo)
            # (3) shared runout: uniform WITHOUT replacement from the pool
            # remaining after hero + opponents (never shares a hole card).
            if runout_size:
                pool = [card for card in base_pool if card not in removed]
                drawn: list[Card] = []
                for _ in range(runout_size):
                    position = rng.randrange(len(pool))
                    pool[position], pool[-1] = pool[-1], pool[position]
                    drawn.append(pool.pop())
                full_board = board_cards + tuple(drawn)
            else:
                full_board = board_cards
            # (4) winning set over all N hands; each winner contributes
            # 1/k_win (ties split equally; heads-up 1/2 is the k_win=2 case).
            if runout_size:
                keys = [
                    evaluate7(combo + full_board).evaluation_key()
                    for combo in players
                ]
            else:
                # River: hoist per-(player, combo) evaluations (pure cache;
                # no RNG or float-order effect on the pinned contract).
                keys = []
                for slot, combo in enumerate(players):
                    cache_key = (slot, combo)
                    evaluation = river_evaluations.get(cache_key)
                    if evaluation is None:
                        evaluation = evaluate7(combo + board_cards)
                        river_evaluations[cache_key] = evaluation
                    keys.append(evaluation.evaluation_key())
            best_key = max(keys)
            winners = [
                index for index, key in enumerate(keys) if key == best_key
            ]
            contribution = 1.0 / len(winners)
            for index in winners:
                accumulators[index] += contribution
            samples_drawn += 1
        # Block-top convergence check: ONLY the hero share's SE is polled.
        hero_share = accumulators[0] / samples_drawn
        hero_standard_error = math.sqrt(
            hero_share * (1.0 - hero_share) / samples_drawn
        )
        if target_se is not None and hero_standard_error <= target_se:
            converged = True
            break

    if samples_drawn == 0:
        # Zero-deal cancelled result: the mean/SE and the Wilson intervals
        # are undefined at n = 0, so the pinned choice is the maximally
        # uninformative all-zero shares with the full unit intervals and
        # effective_sample_size 0.
        return MultiwayEquityResult(
            shares=tuple(0.0 for _ in range(player_count)),
            standard_errors=tuple(0.0 for _ in range(player_count)),
            confidence_intervals=tuple((0.0, 1.0) for _ in range(player_count)),
            confidence_level=confidence_level,
            samples_drawn=0,
            effective_sample_size=0,
            seed=seed,
            converged=False,
            cancelled=True,
            method=METHOD,
        )

    shares = tuple(accumulator / samples_drawn for accumulator in accumulators)
    standard_errors = tuple(
        math.sqrt(share * (1.0 - share) / samples_drawn) for share in shares
    )
    z = statistics.NormalDist().inv_cdf(confidence_level)
    wilson_denominator = 1.0 + z * z / samples_drawn
    confidence_intervals: list[tuple[float, float]] = []
    for share in shares:
        wilson_center = (
            share + z * z / (2 * samples_drawn)
        ) / wilson_denominator
        wilson_half = (
            z
            * math.sqrt(
                share * (1.0 - share) / samples_drawn
                + z * z / (4 * samples_drawn * samples_drawn)
            )
            / wilson_denominator
        )
        confidence_intervals.append(
            (max(0.0, wilson_center - wilson_half),
             min(1.0, wilson_center + wilson_half))
        )
    return MultiwayEquityResult(
        shares=shares,
        standard_errors=standard_errors,
        confidence_intervals=tuple(confidence_intervals),
        confidence_level=confidence_level,
        samples_drawn=samples_drawn,
        effective_sample_size=samples_drawn,
        seed=seed,
        converged=converged,
        cancelled=cancelled,
        method=METHOD,
    )
