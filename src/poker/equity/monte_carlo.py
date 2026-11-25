"""Seeded Monte Carlo heads-up equity estimation (durable spec).

Public import path: consumers import ``poker.equity.monte_carlo`` directly.
There is deliberately NO re-export in ``poker/equity/__init__.py`` — that
package module is outside this task's frozen publication surface, so the
fully qualified module path above is the stable public import for this
feature.

Semantics are frozen by the committed planner handoff for
POKER-EQUITY-MC-001; the committed test-designer handoff is the test
specification and ``tests/equity/test_monte_carlo.py`` pins every behavior
below with in-test oracles only.

v1.0.0 scope
------------
Heads-up equity of a fixed hero two-card hole pair against a weighted
:class:`poker.range.model.Range`, estimated by seeded Monte Carlo simulation
for board sizes 0 (preflop), 3 (flop), 4 (turn) and 5 (river). The estimator
is statistical: ``converged=True`` means 'the precision target was met',
never a stronger claim. Multiway equity, opponent models conditioned on
future runout cards, importance sampling with
``effective_sample_size < samples_drawn`` and variance-reduction techniques
are OUT of v1.0.0.

Generative model
----------------
One simulated deal is:

1. the opponent combo is drawn from the live lattice with the normalized
   range weight as its draw probability (see 'Live lattice and weights');
2. for pre-river boards the remaining board cards are dealt uniformly
   WITHOUT replacement from the live deck minus the drawn combo (a runout
   card can never share a card with the combo);
3. the sample value is 1.0 when the hero's seven-card hand wins, 0.5 on a
   tie and 0.0 on a loss, via ``evaluate7`` plus ``compare``.

ACROSS deals the draws are i.i.d. WITH replacement: every deal redraws the
opponent combo from the full live lattice. The pinned standard-error
formula ``sqrt(p_hat * (1 - p_hat) / n)`` and the convergence guarantee are
valid only for i.i.d. deals; drawing without replacement across deals
would introduce negative correlation and require a finite-population
correction (documented deviation; Efraimidis-Spirakis weighted reservoir
sampling was rejected as unnecessary for one combo per deal). The opponent
combo follows a pre-runout range prior: it is conditioned on hero, board
and dead cards ONLY, never on future runout cards (documented v1.0.0
limitation at pre-river states; river states face no unobserved runout).

Live lattice and weights
------------------------
Per call, one lattice snapshot is built with
``poker.math.combinatorics.enumerate_starting_hands(dead_cards=known)``
where ``known = hero + board + dead_cards`` — strict DECK ``i < j`` order,
the only lattice source. Fraction weights are normalized over the total
LIVE mass only (weights on combos containing known cards are silently
excluded; ignore-dead-weights precedent) — deliberately not the global
``Range.normalized_weights`` denominator, which would misstate equity
whenever the range carries mass on impossible combos. Normalized weights
are converted to float once into a cumulative array over the
positive-weight live combos (in lattice order; zero-weight live combos are
never drawable and are omitted). The mass-conservation invariant
``|sum(w_norm) - 1.0| <= 1e-9`` (relative) fails closed with
``ValueError``; the documented float rounding bound is ``N * 2**-53`` for N
weighted combos.

Sampling algorithm
------------------
Per deal the opponent combo index is ``bisect_right(cumulative, r)`` with
``r = rng.random()`` (clamped to the last index, absorbing the
``<= N * 2**-53`` shortfall of the final cumulative entry below 1.0). For
pre-river boards the runout is drawn by successive ``rng.randrange`` over a
pop loop on the remaining live deck (deterministic given the seed; no
global shuffle state; a runout card can never share a card with the drawn
combo because the combo's cards are removed from the pool first). The RNG
is a call-local ``random.Random(seed)`` instance: no global RNG state is
touched, no parallel reduction, no threads. Negative int seeds are legal
(delegated to ``random.Random`` seeding rules). At river states the hero
evaluation is hoisted out of the deal loop (the runout is empty); pre-river
it cannot be, because the runout changes the hero's seven-card hand.

Estimators
----------
``p_hat`` is a deterministic SEQUENTIAL left-to-right float accumulation of
the sample values, divided by ``n`` (accumulation order is part of the
reproducibility contract; no ``math.fsum``, no parallel reorder).
``standard_error = sqrt(p_hat*(1-p_hat)/n)``.
``z = statistics.NormalDist().inv_cdf(confidence_level)`` (stdlib,
deterministic per CPython version). The confidence interval is the Wilson
score interval — its width stays strictly positive even at ``p_hat`` 0 or
1, so a result never presents itself as a point truth.
``effective_sample_size`` equals ``samples_drawn`` in v1.0.0 (design
effect 1: weights are folded into the i.i.d. draw distribution, no
importance reweighting); the field is the explicit contract point for
future importance-sampling variants, with the invariant
``effective_sample_size <= samples_drawn``.

Early stopping and cancellation
-------------------------------
Deals run in blocks of ``min(64, remaining budget)``; both stop checks
happen at block boundaries. Reaching the precision target
(``standard_error <= target_se``) stops with ``converged=True`` ('precision
target met'); reaching the caller budget ``max_samples`` stops with
``converged=False``. ``target_se=None`` always runs to ``max_samples`` with
``converged=False``. The optional ``should_cancel`` predicate is polled
cooperatively at every block top (the module spawns no threads; the
predicate must be cheap and pure — no I/O guarantees); on cancel the
partial result is RETURNED with ``cancelled=True`` and
``converged=False`` (return-partial, not raise, so callers keep usable
data; the cancel point is deterministic given the seed and the schedule). A
zero-deal cancelled result carries ``equity_estimate=0.0``,
``standard_error=0.0``, ``confidence_interval=(0.0, 1.0)`` (the maximally
uninformative unit interval: endpoints in [0, 1], strictly positive width,
contains every possible estimate) and ``effective_sample_size=0``.
``samples_drawn`` never exceeds ``max_samples``.

Float and reproducibility policy
--------------------------------
Identical ``(seed, hero, board, opponent_range, dead_cards, max_samples,
target_se, confidence_level)`` arguments return bit-identical results
in-process (sequential float accumulation is pinned). Bit-for-bit
reproducibility of the ``random.Random`` stream and float operations is
per-Python-version only and is NOT guaranteed across CPython versions; it
is out of scope. The ``Range`` value object is never
mutated; the lattice order is deterministic for identical inputs.

Fail-closed validation
----------------------
Mirroring the repository's full-enumeration equity module: strict
``type(card) is Card`` identity for ``hero`` and ``board`` items
(subclasses rejected, ``TypeError``); ``hero`` holds precisely two unique
Cards; ``board`` holds precisely 0, 3, 4 or 5 unique Cards
(``ValueError`` otherwise); ``opponent_range`` precisely
:class:`poker.range.model.Range` (strict type identity, ``TypeError``);
``dead_cards`` validation delegates to
``poker.domain.cards.assert_unique_cards`` semantics via the
``enumerate_starting_hands`` call (``isinstance``-based ``TypeError`` for
non-Card entries, ``ValueError`` for duplicates); hero, board and
``dead_cards`` must be pairwise disjoint (``ValueError``); zero mass on
live combos fails closed with
``ValueError('opponent range has no mass on live combos')``. Scalar
parameters: ``max_samples`` a positive plain int (``bool`` rejected by the
repository strict-identity convention); ``target_se`` ``None`` or a
positive real (int or float; ``NaN`` rejected); ``confidence_level`` a
real (int or float) strictly inside ``(0, 1)``; ``seed`` ``None`` or a
plain int (negative legal). ``should_cancel`` is ``None`` or any callable
polled with no arguments.

Version bump rule: any change to this signature or semantics bumps
``EQUITY_MONTE_CARLO_VERSION`` and updates this docstring; earlier callers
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
    "EQUITY_MONTE_CARLO_VERSION",
    "METHOD",
    "MonteCarloEquityResult",
    "monte_carlo_equity",
]

EQUITY_MONTE_CARLO_VERSION = "1.0.0"

METHOD = "monte_carlo"

#: Deals run in blocks of this many deals (or the remaining caller budget);
#: both stop checks and the cooperative cancel poll happen at block tops.
_CHECK_BLOCK = 64

#: Relative float mass-conservation tolerance for the normalized weights
#: (documented rounding bound: N * 2**-53 over N weighted combos).
_MASS_TOLERANCE = 1e-9

#: Legal board arities: 0 = preflop, 3 = flop, 4 = turn, 5 = river.
_VALID_BOARD_SIZES = (0, 3, 4, 5)


@dataclass(frozen=True)
class MonteCarloEquityResult:
    """Seeded Monte Carlo equity outcome (frozen value object).

    ``equity_estimate`` is the sample mean over ``samples_drawn`` i.i.d.
    deals; ``standard_error`` its binomial standard error;
    ``confidence_interval`` the Wilson score interval at
    ``confidence_level``; ``converged=True`` means the caller's precision
    target was met (a statistical statement, never a stronger claim);
    ``cancelled=True`` marks a partial result returned at a cooperative
    cancel point.
    """

    equity_estimate: float
    standard_error: float
    confidence_interval: tuple[float, float]
    confidence_level: float
    samples_drawn: int
    effective_sample_size: int
    seed: int | None
    converged: bool
    cancelled: bool


def _validated_hero_cards(hero: object) -> tuple[Card, Card]:
    """Strict-identity two-card hero validation (fail closed)."""
    try:
        items = list(hero)
    except TypeError:
        raise TypeError(
            f"hero must be a sequence of Card objects, got {type(hero).__name__}"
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
            f"board must be a sequence of Card objects, got {type(board).__name__}"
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
    return max_samples, target_se, confidence_level, seed


def _normalized_cumulative_weights(
    opponent_range: Range, lattice: tuple[tuple[Card, Card], ...]
) -> tuple[list[float], tuple[tuple[Card, Card], ...]]:
    """Cumulative float weights over the positive-weight live lattice combos.

    Normalization uses the total LIVE mass only (weights on combos touching
    known cards are silently excluded; ignore-dead-weights precedent), and
    zero-weight live combos are omitted from the cumulative array because
    they can never be drawn. Fails closed when the float sum deviates from
    1 by more than the pinned relative 1e-9 tolerance.

    Returns ``(cumulative, drawable_combos)``: the strictly increasing
    (non-decreasing) cumulative float weights and the parallel tuple of
    lattice combos in DECK order, so ``bisect_right(cumulative, r)`` indexes
    directly into ``drawable_combos``.
    """
    total_live_mass = Fraction(0)
    for combo in lattice:
        total_live_mass += opponent_range.weight(combo)
    if total_live_mass == 0:
        raise ValueError("opponent range has no mass on live combos")
    cumulative: list[float] = []
    drawable: list[tuple[Card, Card]] = []
    running = 0.0
    for combo in lattice:
        weight = opponent_range.weight(combo)
        if weight == 0:
            continue
        running += float(weight / total_live_mass)
        cumulative.append(running)
        drawable.append(combo)
    if abs(running - 1.0) > _MASS_TOLERANCE * max(1.0, abs(running)):
        raise ValueError(
            "normalized live-combo weights fail the float mass-conservation "
            "check (|sum - 1| must be <= 1e-9 relative; documented rounding "
            f"bound N * 2**-53), got sum {running!r} over "
            f"{len(cumulative)} weighted combos"
        )
    return cumulative, tuple(drawable)


def monte_carlo_equity(
    hero: Sequence[Card],
    board: Sequence[Card],
    opponent_range: Range,
    dead_cards: Sequence[Card] = (),
    *,
    max_samples: int,
    target_se: float | None = None,
    confidence_level: float = 0.95,
    seed: int | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> MonteCarloEquityResult:
    """Seeded Monte Carlo heads-up equity against a weighted range.

    See the module docstring for the durable specification: the generative
    model (range-weighted opponent combo, uniform without-replacement
    runouts, i.i.d. deals with replacement), the live-lattice weight
    normalization with the 1e-9 mass-conservation fail-closed check, the
    sequential-mean/SE/Wilson estimator set, 64-deal block early stopping
    and cooperative cancellation. Raises ``TypeError`` for non-Card items
    in ``hero``/``board`` (strict identity), non-Card items in
    ``dead_cards`` (``assert_unique_cards`` delegate) and a non-``Range``
    ``opponent_range``; ``ValueError`` for wrong hero/board cardinality,
    duplicates, pairwise overlaps, zero mass on live combos, the float
    mass-conservation failure and non-positive or wrongly typed scalar
    parameters. ``converged=True`` means the precision target was met; no
    result field or message claims a true value.
    """
    max_samples, target_se, confidence_level, seed = _validated_scalar_parameters(
        max_samples, target_se, confidence_level, seed
    )
    hero_cards = _validated_hero_cards(hero)
    board_cards = _validated_board_cards(board)
    _fail_on_overlap(set(hero_cards), "hero", set(board_cards), "board")
    if type(opponent_range) is not Range:
        raise TypeError(
            "opponent_range must be a poker.range.model.Range instance, "
            f"got {type(opponent_range).__name__}"
        )
    dead_items = tuple(dead_cards)
    hero_symbols = {card.symbol for card in hero_cards}
    board_symbols = {card.symbol for card in board_cards}
    for card in dead_items:
        symbol = getattr(card, "symbol", None)
        if symbol is None:
            continue  # non-Card entries fail in the delegated validation
        if symbol in hero_symbols:
            raise ValueError(f"dead card {symbol!r} overlaps the hero hand")
        if symbol in board_symbols:
            raise ValueError(f"dead card {symbol!r} overlaps the board")
    known = hero_cards + board_cards + dead_items
    lattice = enumerate_starting_hands(dead_cards=known)
    cumulative, drawable_combos = _normalized_cumulative_weights(
        opponent_range, lattice
    )

    rng = random.Random(seed)
    known_set = set(known)
    base_pool = [card for card in DECK if card not in known_set]
    runout_size = 5 - len(board_cards)
    hero_evaluation_river = (
        evaluate7(hero_cards + board_cards) if runout_size == 0 else None
    )

    samples_drawn = 0
    accumulator = 0.0
    converged = False
    cancelled = False

    while samples_drawn < max_samples:
        if should_cancel is not None and should_cancel():
            cancelled = True
            break
        block = min(_CHECK_BLOCK, max_samples - samples_drawn)
        for _ in range(block):
            # (a) opponent combo: range-weighted draw over the live lattice
            # (i.i.d. with replacement across deals).
            index = bisect.bisect_right(cumulative, rng.random())
            if index == len(cumulative):
                index -= 1  # absorbs the <= N * 2**-53 shortfall below 1.0
            combo = drawable_combos[index]
            # (b) pre-river runout: uniform WITHOUT replacement from the
            # live deck minus the drawn combo (never shares a combo card).
            if runout_size:
                pool = [
                    card
                    for card in base_pool
                    if card != combo[0] and card != combo[1]
                ]
                drawn: list[Card] = []
                for _ in range(runout_size):
                    position = rng.randrange(len(pool))
                    pool[position], pool[-1] = pool[-1], pool[position]
                    drawn.append(pool.pop())
                full_board = board_cards + tuple(drawn)
                hero_evaluation = evaluate7(hero_cards + full_board)
            else:
                full_board = board_cards
                hero_evaluation = hero_evaluation_river
            # (c) sample value: 1.0 win / 0.5 tie / 0.0 loss, accumulated
            # SEQUENTIALLY left-to-right (part of the reproducibility pin).
            outcome = compare(hero_evaluation, evaluate7(combo + full_board))
            if outcome > 0:
                accumulator += 1.0
            elif outcome == 0:
                accumulator += 0.5
            samples_drawn += 1
        estimate = accumulator / samples_drawn
        standard_error = math.sqrt(
            estimate * (1.0 - estimate) / samples_drawn
        )
        if target_se is not None and standard_error <= target_se:
            converged = True
            break

    if samples_drawn == 0:
        # Zero-deal cancelled result: the binomial mean/SE and the Wilson
        # interval are undefined at n = 0, so the pinned choice is the
        # maximally uninformative estimate 0.0 with the full unit interval
        # (endpoints in [0, 1], strictly positive width, containing every
        # possible estimate) and effective_sample_size 0.
        return MonteCarloEquityResult(
            equity_estimate=0.0,
            standard_error=0.0,
            confidence_interval=(0.0, 1.0),
            confidence_level=confidence_level,
            samples_drawn=0,
            effective_sample_size=0,
            seed=seed,
            converged=False,
            cancelled=True,
        )

    z = statistics.NormalDist().inv_cdf(confidence_level)
    wilson_denominator = 1.0 + z * z / samples_drawn
    wilson_center = (
        estimate + z * z / (2 * samples_drawn)
    ) / wilson_denominator
    wilson_half = (
        z
        * math.sqrt(
            estimate * (1.0 - estimate) / samples_drawn
            + z * z / (4 * samples_drawn * samples_drawn)
        )
        / wilson_denominator
    )
    lower = max(0.0, wilson_center - wilson_half)
    upper = min(1.0, wilson_center + wilson_half)
    return MonteCarloEquityResult(
        equity_estimate=estimate,
        standard_error=standard_error,
        confidence_interval=(lower, upper),
        confidence_level=confidence_level,
        samples_drawn=samples_drawn,
        effective_sample_size=samples_drawn,
        seed=seed,
        converged=converged,
        cancelled=cancelled,
    )
