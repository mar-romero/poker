"""Seeded Monte Carlo equity tests for POKER-EQUITY-MC-001 (unittest canonical).

The committed test-designer handoff pins ``python -m unittest`` as the
canonical runner; every case below is a plain ``unittest.TestCase`` method
carrying the designer case IDs A1-A8 / B1-B14 / C1-C3 / D1-D4 / E1-E7 /
F1-F5 / G1-G5 / H1-H4 / I1-I5 as method names.

Oracle independence (O1 precedent of ``tests/equity/test_exact.py``): the
river oracle is an in-test brute force over ``itertools.combinations`` of
``DECK`` minus the known cards — it NEVER calls
``enumerate_starting_hands`` (nor any combinatorics helper) and treats
``evaluate7``/``compare`` as a trusted black-box substrate shared with the
module under test. The pre-river oracle is the pinned generative model
itself (exhaustive live combos x unordered uniform runouts); it pins
legality, weights and uniform without-replacement runout sampling, and is
explicitly NOT conditioned-poker truth.

Statistical budget rule (designer-pinned): ``|estimate - truth| <=
4 * reported_standard_error + 1e-9`` per seed/state (~6.3e-5 two-sided tail
per check, Chebyshev backstop 1/16); the 1e-9 absolute floor makes
degenerate SE=0 states match requirements and absorbs sequential float
rounding (<= n * 2**-53 at n <= 1024).

Test-sizing: dead-card saturation shrinks lattices to 1-10 live combos
(river/turn/flop) and 21 forced-runout combos (preflop); the whole suite
stays in seconds with bounded n.

Substrate facts verified against source before writing these tests:
- ``Range.uniform(dead_cards=())`` exists (``src/poker/range/model.py``)
  and is used for the saturated uniform lattices.
- ``evaluate7`` needs exactly 7 unique Cards and fails closed on
  duplicates, so a literal card-sharing bug (a runout card also held by the
  opponent) would crash the opponent evaluation with ``ValueError``; the
  D4 structural probes therefore (a) use same-rank stand-in cards — which
  keep every probed 7-card hand unique — to demonstrate that a river card
  of the combo's rank flips the hero win into a loss, and (b) probe the
  duplicate-card ``ValueError`` directly to document why literal sharing
  cannot evaluate legally.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import random
import statistics
import threading
import unittest
from fractions import Fraction

from poker.cards.evaluator import compare, evaluate7
from poker.domain.cards import DECK, Card
from poker.equity import monte_carlo as mc_module
from poker.equity.exact import exact_river_equity
from poker.equity.monte_carlo import (
    EQUITY_MONTE_CARLO_VERSION,
    METHOD,
    MonteCarloEquityResult,
    monte_carlo_equity,
)
from poker.range.model import Range

VALIDATION_ERRORS = (ValueError, TypeError)

#: Shared trusted black-box substrate import aliases (planner-pinned).
_evaluate7 = evaluate7
_compare = compare

_SYMBOL_TO_CARD: dict[str, Card] = {card.symbol: card for card in DECK}


def _cards(*symbols: str) -> tuple[Card, ...]:
    return tuple(_SYMBOL_TO_CARD[symbol] for symbol in symbols)


def _pair(*symbols: str) -> tuple[Card, Card]:
    pair = _cards(*symbols)
    assert len(pair) == 2
    return (pair[0], pair[1])


def _dead_excluding(*kept_symbols: str) -> tuple[Card, ...]:
    """Every DECK card except the given symbols (deterministic DECK order)."""
    keep = frozenset(kept_symbols)
    return tuple(card for card in DECK if card.symbol not in keep)


def _single_live_range(*combo_symbols: str) -> Range:
    return Range().set_weight(_pair(*combo_symbols), Fraction(1))


# ---------------------------------------------------------------------------
# River fixtures (O1-oracle-compatible, saturated where noted).
# ---------------------------------------------------------------------------

_HERO_AK: tuple[Card, Card] = _pair("Ah", "Kd")
_HERO_ACES: tuple[Card, Card] = _pair("Ah", "Ad")
_FLOOD_BOARD: tuple[Card, ...] = _cards("Qh", "Jh", "Th", "2c", "3c")
_ACES_BOARD: tuple[Card, ...] = _cards("Kc", "Qc", "7d", "7h", "2s")

#: Half-half river state: saturated lattice {Qc, Jc, 8h, 9h}; (Qc, Jc) makes
#: two pair and LOSES to the hero's A-high straight while (8h, 9h) completes
#: the T-high heart straight flush and WINS; equal weights give true equity
#: precisely 1/2 with genuine per-deal Bernoulli variance.
_HALF_DEAD: tuple[Card, ...] = _dead_excluding(
    "Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Qc", "Jc", "8h", "9h"
)


def _half_range() -> Range:
    return (
        Range()
        .set_weight(_pair("Qc", "Jc"), Fraction(1, 2))
        .set_weight(_pair("8h", "9h"), Fraction(1, 2))
    )


def _third_range() -> Range:
    """Fractional two-combo state: weights 1/3 (hero wins) and 2/3 (loses)."""
    return (
        Range()
        .set_weight(_pair("Qc", "Jc"), Fraction(1, 3))
        .set_weight(_pair("8h", "9h"), Fraction(2, 3))
    )


def _run_half_state(
    max_samples: int = 64,
    seed: int | None = 0,
    **kwargs,
) -> MonteCarloEquityResult:
    """Fresh identical call over the half-half river state."""
    kwargs.setdefault("target_se", None)
    kwargs.setdefault("confidence_level", 0.95)
    return monte_carlo_equity(
        _HERO_AK,
        _FLOOD_BOARD,
        _half_range(),
        _HALF_DEAD,
        max_samples=max_samples,
        seed=seed,
        **kwargs,
    )


def _saturated_uniform_state(
    hero_symbols: tuple[str, str],
    board_symbols: tuple[str, ...],
    live_symbols: tuple[str, ...],
) -> tuple[tuple[Card, Card], tuple[Card, ...], Range, tuple[Card, ...]]:
    """Uniform range + dead set leaving exactly ``live_symbols`` as the deck."""
    keep = hero_symbols + board_symbols + live_symbols
    dead = _dead_excluding(*keep)
    hero = _pair(*hero_symbols)
    board = _cards(*board_symbols)
    rng = Range.uniform(dead_cards=hero + board + dead)
    return hero, board, rng, dead


def _turn_state() -> tuple[tuple[Card, Card], tuple[Card, ...], Range, tuple[Card, ...]]:
    """Turn (board=4): saturated live deck of 5 cards, C(5,2)=10 combos."""
    return _saturated_uniform_state(
        ("Ah", "Kd"), ("Qh", "Jh", "Th", "2c"), ("8h", "9h", "4d", "4h", "Qc")
    )


def _flop_state() -> tuple[tuple[Card, Card], tuple[Card, ...], Range, tuple[Card, ...]]:
    """Flop (board=3): saturated live deck of 5 cards, C(5,2)=10 combos."""
    return _saturated_uniform_state(
        ("Ah", "Kd"), ("Qh", "Jh", "Th"), ("8h", "9h", "4d", "4h", "Qc")
    )


def _preflop_state() -> tuple[tuple[Card, Card], tuple[Card, ...], Range, tuple[Card, ...]]:
    """Preflop (board=0): saturated live deck of 7 cards -> forced runouts."""
    return _saturated_uniform_state(
        ("Ah", "Kd"), (), ("Ac", "Ad", "Kc", "Qc", "Qd", "Jc", "Jd")
    )


def _structural_state() -> tuple[tuple[Card, Card], tuple[Card, ...], Range, tuple[Card, ...]]:
    """Turn L=3 state: live deck {8s, Ks, Kh}, single weighted combo (Ks, Kh).

    The forced legal runout is the lone non-combo live card 8s: hero (Ah, Ad)
    holds pair aces and beats the opponent's pair of kings, and no straight
    is completable for either side (the board 2 3 7 9 contains no
    four-to-straight; an earlier Q-J-T board design was replaced because it
    gave the hero broadway on any king river and the opponent broadway on
    an ace river). Any river card of the combo's rank would instead give
    the opponent trip kings against the hero's pair of aces (see the D4
    probes).
    """
    dead = _dead_excluding("Ah", "Ad", "2c", "3d", "7h", "9c", "8s", "Ks", "Kh")
    return (
        _pair("Ah", "Ad"),
        _cards("2c", "3d", "7h", "9c"),
        _single_live_range("Ks", "Kh"),
        dead,
    )


# ---------------------------------------------------------------------------
# O1 independent brute-force river oracle (never enumerate_starting_hands).
# ---------------------------------------------------------------------------


def _oracle_river_equity(
    hero: tuple[Card, Card],
    board: tuple[Card, ...],
    opponent_range: Range,
    dead_cards: tuple[Card, ...] = (),
) -> tuple[Fraction, Fraction, Fraction, Fraction, int]:
    """Brute-force (equity, hero_wins, ties, opponent_wins, combo_count)."""
    known = frozenset(hero) | frozenset(board) | frozenset(dead_cards)
    live = [card for card in DECK if card not in known]
    combos = list(itertools.combinations(live, 2))
    total = Fraction(0)
    for combo in combos:
        total += opponent_range.weight(combo)
    hero_eval = _evaluate7(tuple(hero) + tuple(board))
    hero_wins = ties = opponent_wins = Fraction(0)
    for combo in combos:
        outcome = _compare(hero_eval, _evaluate7(tuple(combo) + tuple(board)))
        weight = opponent_range.weight(combo) / total
        if outcome > 0:
            hero_wins += weight
        elif outcome == 0:
            ties += weight
        else:
            opponent_wins += weight
    equity = hero_wins + ties / 2
    return equity, hero_wins, ties, opponent_wins, len(combos)


def _generative_model_equity(
    hero: tuple[Card, Card],
    board: tuple[Card, ...],
    opponent_range: Range,
    dead_cards: tuple[Card, ...] = (),
) -> Fraction:
    """Pre-river generative-model oracle (legality/weights/runout uniformity).

    Exhaustive enumeration over live combos x unordered uniform runouts:
    E = sum over combos of w_norm(combo) * mean(sample value over every
    uniform runout from the deck excluding the combo's own cards). This is
    the pinned generative model, explicitly NOT conditioned-poker equity.
    """
    known = frozenset(hero) | frozenset(board) | frozenset(dead_cards)
    live = [card for card in DECK if card not in known]
    combos = list(itertools.combinations(live, 2))
    total = Fraction(0)
    for combo in combos:
        total += opponent_range.weight(combo)
    need = 5 - len(board)
    expected = Fraction(0)
    for combo in combos:
        weight = opponent_range.weight(combo) / total
        pool = [card for card in live if card not in combo]
        runouts = list(itertools.combinations(pool, need))
        accumulator = Fraction(0)
        for runout in runouts:
            full_board = tuple(board) + tuple(runout)
            outcome = _compare(
                _evaluate7(tuple(hero) + full_board),
                _evaluate7(tuple(combo) + full_board),
            )
            if outcome > 0:
                accumulator += Fraction(1)
            elif outcome == 0:
                accumulator += Fraction(1, 2)
        expected += weight * accumulator / len(runouts)
    return expected


def _recompute_wilson(
    estimate: float, samples: int, confidence_level: float
) -> tuple[float, float]:
    """In-test independent Wilson recomputation (shared NormalDist substrate)."""
    z = statistics.NormalDist().inv_cdf(confidence_level)
    denominator = 1.0 + z * z / samples
    center = (estimate + z * z / (2 * samples)) / denominator
    half = (
        z
        * math.sqrt(
            estimate * (1.0 - estimate) / samples
            + z * z / (4 * samples * samples)
        )
        / denominator
    )
    return max(0.0, center - half), min(1.0, center + half)


def _cancel_after_first_block() -> callable:
    """Deterministic False-then-True cooperative cancel schedule."""
    calls = {"count": 0}

    def should_cancel() -> bool:
        calls["count"] += 1
        return calls["count"] > 1

    return should_cancel


# ---------------------------------------------------------------------------
# A-series: module surface, contract, purity (P01-P08).
# ---------------------------------------------------------------------------


class MonteCarloEquityTests(unittest.TestCase):
    """P-series cases (designer handoff IDs preserved)."""

    maxDiff = None

    # -- A-series -----------------------------------------------------------

    def test_p01_version_method_and_all_pins(self):
        self.assertEqual(EQUITY_MONTE_CARLO_VERSION, "1.0.0")
        self.assertEqual(METHOD, "monte_carlo")
        self.assertEqual(
            sorted(mc_module.__all__),
            sorted(
                [
                    "EQUITY_MONTE_CARLO_VERSION",
                    "METHOD",
                    "MonteCarloEquityResult",
                    "monte_carlo_equity",
                ]
            ),
        )
        doc = (mc_module.__doc__ or "").lower()
        for fragment in (
            "generative model",
            "with replacement",
            "wilson",
            "cancellation",
            "effective_sample_size",
            "1e-9",
            "64",
        ):
            self.assertIn(fragment, doc)

    def test_p02_result_field_set_and_order(self):
        self.assertTrue(dataclasses.is_dataclass(MonteCarloEquityResult))
        self.assertTrue(MonteCarloEquityResult.__dataclass_params__.frozen)
        names = [field.name for field in dataclasses.fields(MonteCarloEquityResult)]
        self.assertEqual(
            names,
            [
                "equity_estimate",
                "standard_error",
                "confidence_interval",
                "confidence_level",
                "samples_drawn",
                "effective_sample_size",
                "seed",
                "converged",
                "cancelled",
            ],
        )

    def test_p03_result_frozen_and_replace(self):
        result = _run_half_state(max_samples=64, seed=3)
        with self.assertRaises(AttributeError):
            result.equity_estimate = 0.0
        replaced = dataclasses.replace(result, seed=9)
        self.assertEqual(replaced.seed, 9)
        self.assertEqual(replaced.equity_estimate, result.equity_estimate)
        self.assertEqual(replaced.samples_drawn, result.samples_drawn)
        again = _run_half_state(max_samples=64, seed=3)
        self.assertEqual(result, again)

    def test_p04_no_exactness_claim(self):
        for field in dataclasses.fields(MonteCarloEquityResult):
            self.assertNotIn("exact", field.name.lower(), field.name)
        result = _run_half_state(max_samples=64, seed=3)
        self.assertIs(type(result.converged), bool)
        self.assertIs(type(result.cancelled), bool)
        doc = (mc_module.__doc__ or "").lower()
        self.assertNotIn("exact", doc)

    def test_p05_seed_and_confidence_roundtrip(self):
        result = monte_carlo_equity(
            _HERO_AK,
            _FLOOD_BOARD,
            _half_range(),
            _HALF_DEAD,
            max_samples=64,
            target_se=None,
            confidence_level=0.9,
            seed=11,
        )
        self.assertEqual(result.seed, 11)
        self.assertEqual(result.confidence_level, 0.9)
        unseeded = monte_carlo_equity(
            _HERO_AK,
            _FLOOD_BOARD,
            _half_range(),
            _HALF_DEAD,
            max_samples=64,
            target_se=None,
            confidence_level=0.9,
            seed=None,
        )
        self.assertIsNone(unseeded.seed)

    def test_p06_range_value_object_purity(self):
        rng = _half_range()
        before_mass = rng.total_mass()
        before_weights = (
            rng.weight(_pair("Qc", "Jc")),
            rng.weight(_pair("8h", "9h")),
        )
        _run_half_state(max_samples=64, seed=5)
        self.assertEqual(rng.total_mass(), before_mass)
        self.assertEqual(rng.weight(_pair("Qc", "Jc")), before_weights[0])
        self.assertEqual(rng.weight(_pair("8h", "9h")), before_weights[1])

    def test_p07_no_global_rng_state_mutation(self):
        state = random.getstate()
        _run_half_state(max_samples=64, seed=6)
        self.assertEqual(random.getstate(), state)

    def test_p08_no_threads_spawned(self):
        before = threading.active_count()
        first = _run_half_state(max_samples=64, seed=8)
        second = _run_half_state(max_samples=64, seed=8)
        self.assertEqual(threading.active_count(), before)
        self.assertEqual(first, second)

    # -- B7 (positive legal board arities) -----------------------------------

    def test_p07_legal_board_arities_run(self):
        for size in (0, 3, 4, 5):
            with self.subTest(size=size):
                board = _FLOOD_BOARD[:size]
                rng = Range.uniform(dead_cards=_HERO_AK + board)
                result = monte_carlo_equity(
                    _HERO_AK,
                    board,
                    rng,
                    (),
                    max_samples=64,
                    target_se=None,
                    confidence_level=0.95,
                    seed=0,
                )
                self.assertEqual(result.samples_drawn, 64)
                self.assertFalse(result.converged)
                self.assertFalse(result.cancelled)
                self.assertGreaterEqual(result.equity_estimate, 0.0)
                self.assertLessEqual(result.equity_estimate, 1.0)

    # -- C-series ------------------------------------------------------------

    def test_p09_degenerate_single_combo_triplet(self):
        # WIN: hero A-high straight vs single live combo (Qc, Jc) two pair.
        dead = _dead_excluding(
            "Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Qc", "Jc"
        )
        for seed in (7, None):
            with self.subTest(state="win", seed=seed):
                result = monte_carlo_equity(
                    _HERO_AK, _FLOOD_BOARD, _single_live_range("Qc", "Jc"),
                    dead, max_samples=64, target_se=None,
                    confidence_level=0.95, seed=seed,
                )
                self.assertEqual(result.equity_estimate, 1.0)
                self.assertEqual(result.standard_error, 0.0)
                self.assertEqual(result.samples_drawn, 64)
        # TIE: single live combo (Ac, Kh) plays the same A-high straight.
        # Every deal is the constant sample value 0.5, so the estimate is
        # exactly 0.5; the pinned SE formula sqrt(p_hat*(1-p_hat)/n) is the
        # Bernoulli-formula SE, which at p_hat = 0.5 is sqrt(0.25/n) and NOT
        # zero (the designer's 'SE exactly 0.0 at degenerate states'
        # assumption holds only at p_hat in {0, 1}; the planner-pinned
        # formula is the rule, so the fixture expectation is corrected).
        dead = _dead_excluding(
            "Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Ac", "Kh"
        )
        for seed in (7, None):
            with self.subTest(state="tie", seed=seed):
                result = monte_carlo_equity(
                    _HERO_AK, _FLOOD_BOARD, _single_live_range("Ac", "Kh"),
                    dead, max_samples=64, target_se=None,
                    confidence_level=0.95, seed=seed,
                )
                self.assertEqual(result.equity_estimate, 0.5)
                self.assertEqual(
                    result.standard_error, math.sqrt(0.25 / 64)
                )
        # LOSS: hero two pair 3s/2s vs single live combo (Qs, Qc) trips.
        hero = _pair("2c", "3c")
        board = _cards("Qh", "Jh", "Th", "2d", "3d")
        dead = _dead_excluding(
            "2c", "3c", "Qh", "Jh", "Th", "2d", "3d", "Qs", "Qc"
        )
        for seed in (7, None):
            with self.subTest(state="loss", seed=seed):
                result = monte_carlo_equity(
                    hero, board, _single_live_range("Qs", "Qc"),
                    dead, max_samples=64, target_se=None,
                    confidence_level=0.95, seed=seed,
                )
                self.assertEqual(result.equity_estimate, 0.0)
                self.assertEqual(result.standard_error, 0.0)
                self.assertEqual(result.samples_drawn, 64)

    def test_p10_dead_combo_mass_contributes_zero(self):
        hero = _HERO_AK
        dead = _cards("9c")
        rng = (
            Range()
            .set_weight(_pair("Qc", "Jc"), Fraction(1, 2))
            .set_weight(_pair("8h", "9h"), Fraction(1, 2))
            .set_weight(_pair("9c", "8d"), Fraction(1, 2))
            .set_weight(_pair("Ah", "8d"), Fraction(3, 4))
        )
        equity, *_ = _oracle_river_equity(hero, _FLOOD_BOARD, rng, dead)
        # Live-mass denominator discriminator: the range's global mass is
        # 9/4 (the two known-combo weights included); a global normalized
        # denominator would move the truth away from exactly 1/2.
        self.assertEqual(equity, Fraction(1, 2))
        for seed in (0, 1):
            result = monte_carlo_equity(
                hero, _FLOOD_BOARD, rng, dead,
                max_samples=512, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(equity)),
                4 * result.standard_error + 1e-9,
            )
        # Degenerate variant: one live combo plus dead-combo mass is exact.
        degenerate = (
            Range()
            .set_weight(_pair("Qc", "Jc"), Fraction(1, 2))
            .set_weight(_pair("9c", "8d"), Fraction(1, 2))
        )
        result = monte_carlo_equity(
            hero, _FLOOD_BOARD, degenerate, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=3,
        )
        self.assertEqual(result.equity_estimate, 1.0)
        self.assertEqual(result.standard_error, 0.0)

    def test_p11_dead_card_removal_respected(self):
        hero = _HERO_ACES
        dead = _cards("9c")
        rng = Range.uniform(dead_cards=hero + _ACES_BOARD + dead)
        equity, _, _, _, count = _oracle_river_equity(
            hero, _ACES_BOARD, rng, dead
        )
        self.assertEqual(count, 946)  # C(44, 2)
        for seed in (0, 1):
            result = monte_carlo_equity(
                hero, _ACES_BOARD, rng, dead,
                max_samples=256, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(equity)),
                4 * result.standard_error + 1e-9,
            )

    # -- D-series ------------------------------------------------------------

    def test_p12_turn_generative_model_agreement(self):
        hero, board, rng, dead = _turn_state()
        expected = _generative_model_equity(hero, board, rng, dead)
        # The oracle is independent brute force over the pinned generative
        # model (no hardcoded poker strength claim: runout cards interact
        # with opponent holdings).
        self.assertIsInstance(expected, Fraction)
        self.assertGreaterEqual(expected, 0)
        self.assertLessEqual(expected, 1)
        for seed in (0, 1):
            result = monte_carlo_equity(
                hero, board, rng, dead,
                max_samples=512, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(expected)),
                4 * result.standard_error + 1e-9,
            )

    def test_p13_flop_generative_model_agreement(self):
        hero, board, rng, dead = _flop_state()
        expected = _generative_model_equity(hero, board, rng, dead)
        self.assertIsInstance(expected, Fraction)
        self.assertGreaterEqual(expected, 0)
        self.assertLessEqual(expected, 1)
        for seed in (0, 1):
            result = monte_carlo_equity(
                hero, board, rng, dead,
                max_samples=512, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(expected)),
                4 * result.standard_error + 1e-9,
            )

    def test_p14_preflop_forced_runout_agreement(self):
        hero, board, rng, dead = _preflop_state()
        expected = _generative_model_equity(hero, board, rng, dead)
        # Saturated 7-live-card deck: every combo leaves exactly one runout,
        # so the generative oracle is a small closed-form mixture.
        self.assertIsInstance(expected, Fraction)
        for seed in (0, 1):
            result = monte_carlo_equity(
                hero, board, rng, dead,
                max_samples=256, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(expected)),
                4 * result.standard_error + 1e-9,
            )

    def test_p15_combo_runout_never_share_card_structural(self):
        hero, board, rng, dead = _structural_state()
        combo = _pair("Ks", "Kh")
        result = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        # The single legal (combo, runout) outcome is a hero WIN on every deal.
        self.assertEqual(result.equity_estimate, 1.0)
        self.assertEqual(result.standard_error, 0.0)
        self.assertEqual(result.samples_drawn, 64)
        # Legal-deal sanity probe (the forced 8s river): hero's pair of aces
        # beats the opponent's pair of kings.
        legal = _compare(
            _evaluate7(hero + board + _cards("8s")),
            _evaluate7(combo + board + _cards("8s")),
        )
        self.assertEqual(legal, 1)
        # Both illegal shared-card alternatives flip the outcome: a river
        # king gives the opponent trip kings against the hero's pair of
        # aces (same-rank stand-in cards keep every probed hand unique).
        for stand_in in ("Kc", "Kd"):
            with self.subTest(stand_in=stand_in):
                flipped = _compare(
                    _evaluate7(hero + board + _cards(stand_in)),
                    _evaluate7(combo + board + _cards(stand_in)),
                )
                self.assertEqual(flipped, -1)
        # A literal shared runout card cannot even evaluate: the opponent's
        # seven cards would contain the runout card twice.
        with self.assertRaises(ValueError):
            _evaluate7(combo + board + _cards("Ks"))

    # -- E-series ------------------------------------------------------------

    def test_p16_se_formula_invariant(self):
        result = _run_half_state(max_samples=256, seed=0)
        n = result.samples_drawn
        estimate = result.equity_estimate
        expected = math.sqrt(estimate * (1.0 - estimate) / n)
        self.assertLessEqual(
            abs(result.standard_error - expected),
            1e-12 * max(1.0, result.standard_error),
        )

    def test_p17_se_halves_when_n_quadruples(self):
        small = _run_half_state(max_samples=256, seed=0)
        large = _run_half_state(max_samples=1024, seed=0)
        ratio = large.standard_error / small.standard_error
        self.assertLessEqual(abs(ratio - 0.5), 0.05)
        self.assertGreaterEqual(small.standard_error, 0.0)
        self.assertGreaterEqual(large.standard_error, 0.0)

    def test_p18_effective_sample_size_equals_n(self):
        for max_samples in (64, 200):
            result = _run_half_state(max_samples=max_samples, seed=1)
            with self.subTest(max_samples=max_samples):
                self.assertEqual(
                    result.effective_sample_size, result.samples_drawn
                )
                self.assertLessEqual(
                    result.effective_sample_size, result.samples_drawn
                )

    def test_p19_ci_contains_estimate_and_unit_bounds(self):
        states = [
            (_run_half_state(max_samples=256, seed=0),),
            (
                monte_carlo_equity(
                    _HERO_AK,
                    _FLOOD_BOARD,
                    _single_live_range("Qc", "Jc"),
                    _dead_excluding(
                        "Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Qc", "Jc"
                    ),
                    max_samples=64,
                    target_se=None,
                    confidence_level=0.95,
                    seed=0,
                ),
            ),
            (
                monte_carlo_equity(
                    _pair("2c", "3c"),
                    _cards("Qh", "Jh", "Th", "2d", "3d"),
                    _single_live_range("Qs", "Qc"),
                    _dead_excluding(
                        "2c", "3c", "Qh", "Jh", "Th", "2d", "3d", "Qs", "Qc"
                    ),
                    max_samples=64,
                    target_se=None,
                    confidence_level=0.95,
                    seed=0,
                ),
            ),
        ]
        for (result,) in states:
            lower, upper = result.confidence_interval
            self.assertGreaterEqual(lower, 0.0)
            self.assertLessEqual(upper, 1.0)
            self.assertLessEqual(lower, result.equity_estimate + 1e-12)
            self.assertLessEqual(result.equity_estimate, upper + 1e-12)

    def test_p20_wilson_width_positive_at_degenerate_p(self):
        win_state = monte_carlo_equity(
            _HERO_AK,
            _FLOOD_BOARD,
            _single_live_range("Qc", "Jc"),
            _dead_excluding("Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Qc", "Jc"),
            max_samples=64,
            target_se=None,
            confidence_level=0.95,
            seed=0,
        )
        loss_state = monte_carlo_equity(
            _pair("2c", "3c"),
            _cards("Qh", "Jh", "Th", "2d", "3d"),
            _single_live_range("Qs", "Qc"),
            _dead_excluding("2c", "3c", "Qh", "Jh", "Th", "2d", "3d", "Qs", "Qc"),
            max_samples=64,
            target_se=None,
            confidence_level=0.95,
            seed=0,
        )
        for name, result in (("p_hat=1", win_state), ("p_hat=0", loss_state)):
            with self.subTest(state=name):
                lower, upper = result.confidence_interval
                self.assertGreater(upper - lower, 0.0)
                self.assertGreaterEqual(lower, 0.0)
                self.assertLessEqual(upper, 1.0)

    def test_p21_wilson_recomputation_match(self):
        result = _run_half_state(max_samples=256, seed=0)
        lower, upper = _recompute_wilson(
            result.equity_estimate,
            result.samples_drawn,
            result.confidence_level,
        )
        got_lower, got_upper = result.confidence_interval
        self.assertLessEqual(abs(got_lower - lower), 1e-9)
        self.assertLessEqual(abs(got_upper - upper), 1e-9)

    def test_p22_confidence_level_monotone_width(self):
        narrow = monte_carlo_equity(
            _HERO_AK, _FLOOD_BOARD, _half_range(), _HALF_DEAD,
            max_samples=256, target_se=None,
            confidence_level=0.90, seed=0,
        )
        wide = monte_carlo_equity(
            _HERO_AK, _FLOOD_BOARD, _half_range(), _HALF_DEAD,
            max_samples=256, target_se=None,
            confidence_level=0.99, seed=0,
        )
        self.assertEqual(narrow.confidence_level, 0.90)
        self.assertEqual(wide.confidence_level, 0.99)
        self.assertLess(narrow.confidence_interval[1] - narrow.confidence_interval[0],
                        wide.confidence_interval[1] - wide.confidence_interval[0])

    # -- F-series ------------------------------------------------------------

    def test_p23_converged_at_first_check(self):
        result = monte_carlo_equity(
            _HERO_AK,
            _FLOOD_BOARD,
            _single_live_range("Qc", "Jc"),
            _dead_excluding("Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Qc", "Jc"),
            max_samples=1024,
            target_se=0.1,
            confidence_level=0.95,
            seed=0,
        )
        self.assertTrue(result.converged)
        self.assertFalse(result.cancelled)
        self.assertEqual(result.samples_drawn, 64)
        self.assertLessEqual(result.standard_error, 0.1)

    def test_p24_target_none_runs_to_max(self):
        result = _run_half_state(max_samples=200, seed=0)
        self.assertFalse(result.converged)
        self.assertFalse(result.cancelled)
        self.assertEqual(result.samples_drawn, 200)

    def test_p25_max_samples_boundaries(self):
        one = _run_half_state(max_samples=1, seed=0)
        self.assertEqual(one.samples_drawn, 1)
        self.assertFalse(one.converged)
        self.assertFalse(one.cancelled)
        sixty_four = _run_half_state(max_samples=64, seed=0)
        self.assertEqual(sixty_four.samples_drawn, 64)
        self.assertFalse(sixty_four.converged)
        for max_samples in (1, 64):
            result = _run_half_state(max_samples=max_samples, seed=0)
            with self.subTest(max_samples=max_samples):
                self.assertGreater(result.samples_drawn, 0)
                self.assertLessEqual(result.samples_drawn, max_samples)

    def test_p26_unreachable_target_not_converged(self):
        result = _run_half_state(max_samples=128, seed=0, target_se=1e-12)
        self.assertFalse(result.converged)
        self.assertFalse(result.cancelled)
        self.assertEqual(result.samples_drawn, 128)

    def test_p27_converged_implies_precision_met(self):
        degenerate = monte_carlo_equity(
            _HERO_AK,
            _FLOOD_BOARD,
            _single_live_range("Qc", "Jc"),
            _dead_excluding("Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Qc", "Jc"),
            max_samples=256,
            target_se=0.25,
            confidence_level=0.95,
            seed=0,
        )
        self.assertTrue(degenerate.converged)
        self.assertLessEqual(degenerate.standard_error, 0.25)
        positive = monte_carlo_equity(
            _HERO_AK, _FLOOD_BOARD, _half_range(), _HALF_DEAD,
            max_samples=256, target_se=0.5,
            confidence_level=0.95, seed=0,
        )
        self.assertTrue(positive.converged)
        self.assertLessEqual(positive.standard_error, 0.5)

    # -- G-series ------------------------------------------------------------

    def test_n15_immediate_cancel_zero_deals(self):
        result = _run_half_state(max_samples=64, seed=0, should_cancel=lambda: True)
        self.assertEqual(result.samples_drawn, 0)
        self.assertEqual(result.effective_sample_size, 0)
        self.assertTrue(result.cancelled)
        self.assertFalse(result.converged)
        self.assertEqual(result.equity_estimate, 0.0)
        lower, upper = result.confidence_interval
        self.assertGreaterEqual(lower, 0.0)
        self.assertLessEqual(upper, 1.0)

    def test_p28_cancel_after_first_check(self):
        result = _run_half_state(
            max_samples=128, seed=0, should_cancel=_cancel_after_first_block()
        )
        self.assertEqual(result.samples_drawn, 64)
        self.assertTrue(result.cancelled)
        self.assertFalse(result.converged)

    def test_p29_cancelled_result_deterministic(self):
        first = _run_half_state(
            max_samples=128, seed=0, should_cancel=_cancel_after_first_block()
        )
        second = _run_half_state(
            max_samples=128, seed=0, should_cancel=_cancel_after_first_block()
        )
        self.assertEqual(first, second)
        self.assertTrue(first.cancelled)

    def test_p30_cancelled_partial_result_valid(self):
        result = monte_carlo_equity(
            _HERO_AK, _FLOOD_BOARD, _half_range(), _HALF_DEAD,
            max_samples=128, target_se=0.001,
            confidence_level=0.95, seed=0,
            should_cancel=_cancel_after_first_block(),
        )
        self.assertTrue(result.cancelled)
        self.assertFalse(result.converged)
        self.assertGreaterEqual(result.equity_estimate, 0.0)
        self.assertLessEqual(result.equity_estimate, 1.0)
        self.assertGreaterEqual(result.standard_error, 0.0)
        lower, upper = result.confidence_interval
        self.assertLessEqual(lower, result.equity_estimate + 1e-12)
        self.assertLessEqual(result.equity_estimate, upper + 1e-12)

    def test_p31_cancel_never_raises_and_single_threaded(self):
        before = threading.active_count()
        first = _run_half_state(max_samples=64, seed=0, should_cancel=lambda: True)
        second = _run_half_state(
            max_samples=128, seed=0, should_cancel=_cancel_after_first_block()
        )
        self.assertEqual(threading.active_count(), before)
        self.assertTrue(first.cancelled)
        self.assertTrue(second.cancelled)

    # -- H-series ------------------------------------------------------------

    def test_p32_same_seed_bit_identical(self):
        river_first = _run_half_state(max_samples=64, seed=0)
        river_second = _run_half_state(max_samples=64, seed=0)
        self.assertEqual(river_first, river_second)
        hero, board, rng, dead = _turn_state()
        turn_first = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        turn_second = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        self.assertEqual(turn_first, turn_second)
        hero, board, rng, dead = _flop_state()
        flop_first = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        flop_second = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        self.assertEqual(flop_first, flop_second)

    def test_p33_different_seeds_differ_statistically(self):
        estimates = [
            _run_half_state(max_samples=256, seed=seed).equity_estimate
            for seed in (0, 1, 2, 3)
        ]
        self.assertNotEqual(len(set(estimates)), 1)

    def test_p34_seed_none_nondeterministic_bounded(self):
        results = [
            _run_half_state(max_samples=512, seed=None) for _ in range(4)
        ]
        for result in results:
            self.assertIsNone(result.seed)
        estimates = [result.equity_estimate for result in results]
        self.assertNotEqual(len(set(estimates)), 1)

    def test_p35_negative_seed_reproducible(self):
        first = _run_half_state(max_samples=64, seed=-5)
        second = _run_half_state(max_samples=64, seed=-5)
        self.assertEqual(first, second)
        self.assertEqual(first.seed, -5)

    # -- I-series ------------------------------------------------------------

    def test_p36_degenerate_states_exact_oracle_match(self):
        cases = [
            (
                _HERO_AK,
                _FLOOD_BOARD,
                _single_live_range("Qc", "Jc"),
                _dead_excluding(
                    "Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Qc", "Jc"
                ),
            ),
            (
                _HERO_AK,
                _FLOOD_BOARD,
                _single_live_range("Ac", "Kh"),
                _dead_excluding(
                    "Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "Ac", "Kh"
                ),
            ),
            (
                _pair("2c", "3c"),
                _cards("Qh", "Jh", "Th", "2d", "3d"),
                _single_live_range("Qs", "Qc"),
                _dead_excluding(
                    "2c", "3c", "Qh", "Jh", "Th", "2d", "3d", "Qs", "Qc"
                ),
            ),
        ]
        for hero, board, rng, dead in cases:
            equity, _, _, _, count = _oracle_river_equity(hero, board, rng, dead)
            self.assertEqual(count, 1)
            for seed in (0, None):
                result = monte_carlo_equity(
                    hero, board, rng, dead,
                    max_samples=64, target_se=None,
                    confidence_level=0.95, seed=seed,
                )
                self.assertLessEqual(
                    abs(result.equity_estimate - float(equity)), 1e-9
                )

    def test_p37_fractional_two_combo_oracle_agreement(self):
        hero = _HERO_AK
        board = _FLOOD_BOARD
        dead = _HALF_DEAD
        rng = _third_range()
        equity, _, _, _, _ = _oracle_river_equity(hero, board, rng, dead)
        self.assertEqual(equity, Fraction(1, 3))
        for seed in (0, 1, 2):
            result = monte_carlo_equity(
                hero, board, rng, dead,
                max_samples=512, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(equity)),
                4 * result.standard_error + 1e-9,
            )

    def test_p38_moderate_uniform_river_oracle_agreement(self):
        hero = _HERO_ACES
        board = _ACES_BOARD
        rng = Range.uniform()
        equity, _, _, _, count = _oracle_river_equity(hero, board, rng)
        self.assertEqual(count, 990)  # C(45, 2)
        for seed in (0, 1):
            result = monte_carlo_equity(
                hero, board, rng, (),
                max_samples=256, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(equity)),
                4 * result.standard_error + 1e-9,
            )

    def test_p39_secondary_exact_engine_cross_check_NON_ORACLE(self):
        # NON-ORACLE cross-check: the full-enumeration engine is repository
        # code, not independent truth; this case is internal consistency only.
        hero = _HERO_AK
        board = _FLOOD_BOARD
        dead = _HALF_DEAD
        rng = _half_range()
        reference = exact_river_equity(hero, board, rng, dead_cards=dead)
        for seed in (0, 1):
            result = monte_carlo_equity(
                hero, board, rng, dead,
                max_samples=256, target_se=None,
                confidence_level=0.95, seed=seed,
            )
            self.assertLessEqual(
                abs(result.equity_estimate - float(reference.equity)),
                4 * result.standard_error + 1e-9,
            )

    def test_p40_pre_river_legality_determinism_only(self):
        # Pre-river agreement is asserted against the pinned generative model
        # only (D-series); here legality + determinism, no conditioned-poker
        # exact-agreement claim (documented v1.0.0 limitation).
        hero, board, rng, dead = _turn_state()
        turn_first = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        turn_second = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        self.assertEqual(turn_first, turn_second)
        hero, board, rng, dead = _flop_state()
        flop_first = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        flop_second = monte_carlo_equity(
            hero, board, rng, dead,
            max_samples=64, target_se=None,
            confidence_level=0.95, seed=0,
        )
        self.assertEqual(flop_first, flop_second)


# ---------------------------------------------------------------------------
# B-series: fail-closed validation (N01-N14).
# ---------------------------------------------------------------------------


class MonteCarloEquityValidationTests(unittest.TestCase):
    """N-series fail-closed validation cases (designer handoff IDs)."""

    maxDiff = None

    _HERO = _pair("Ah", "Kd")
    _BOARD = _FLOOD_BOARD

    def _positive_range(self) -> Range:
        return _single_live_range("Qc", "Jc")

    # -- B1-B4: hero ---------------------------------------------------------

    def test_n01_hero_non_card_raises_TypeError(self):
        bad_hero = ("As", _SYMBOL_TO_CARD["Kd"])
        with self.assertRaises(TypeError):
            monte_carlo_equity(
                bad_hero, self._BOARD, self._positive_range(),
                max_samples=64, seed=0,
            )

    def test_n02_hero_cardinality_1_and_3(self):
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                _cards("Ah"), self._BOARD, self._positive_range(),
                max_samples=64, seed=0,
            )
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                _cards("Ah", "Kd", "Qc"), self._BOARD, self._positive_range(),
                max_samples=64, seed=0,
            )

    def test_n03_duplicate_hero_card(self):
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                _cards("Ah", "Ah"), self._BOARD, self._positive_range(),
                max_samples=64, seed=0,
            )

    def test_n04_hero_card_subclass_rejected(self):
        class _SubCard(Card):
            pass

        sub = _SubCard("A", "s")
        with self.assertRaises(TypeError):
            monte_carlo_equity(
                (sub, _SYMBOL_TO_CARD["Kd"]), self._BOARD,
                self._positive_range(), max_samples=64, seed=0,
            )

    # -- B5-B7: board --------------------------------------------------------

    def test_n05_board_arity_loop(self):
        base = _cards("Kc", "Qc", "7d", "7h", "2s")
        variants = {
            1: base[:1],
            2: base[:2],
            6: base + _cards("3d"),
            7: base + _cards("3d", "4d"),
        }
        for size, board in variants.items():
            with self.subTest(size=size):
                with self.assertRaises(ValueError):
                    monte_carlo_equity(
                        _pair("Ah", "Ad"), board, self._positive_range(),
                        max_samples=64, seed=0,
                    )

    def test_n06_board_non_card_and_duplicates(self):
        bad_board = _cards("Qh", "Jh", "Th", "2c") + ("3c",)
        bad_board = bad_board[:4] + ("not-a-card",)
        with self.assertRaises(TypeError):
            monte_carlo_equity(
                self._HERO, bad_board, self._positive_range(),
                max_samples=64, seed=0,
            )
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                self._HERO, _cards("Kc", "Kc", "7d", "7h", "2s"),
                self._positive_range(), max_samples=64, seed=0,
            )

    # -- B8-B11: dead_cards --------------------------------------------------

    def test_n08_dead_non_card_raises(self):
        with self.assertRaises(TypeError):
            monte_carlo_equity(
                self._HERO, self._BOARD, self._positive_range(),
                dead_cards=("9c",), max_samples=64, seed=0,
            )

    def test_n09_duplicate_dead_cards(self):
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                self._HERO, self._BOARD, self._positive_range(),
                dead_cards=_cards("9c", "9c"), max_samples=64, seed=0,
            )

    def test_n10_dead_overlaps_hero(self):
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                self._HERO, self._BOARD, self._positive_range(),
                dead_cards=_cards("Ah"), max_samples=64, seed=0,
            )

    def test_n11_dead_overlaps_board(self):
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                self._HERO, self._BOARD, self._positive_range(),
                dead_cards=_cards("Qh"), max_samples=64, seed=0,
            )

    # -- B12-B13: range ------------------------------------------------------

    def test_n12_non_range_and_range_subclass_rejected(self):
        for bad in ({}, "AA"):
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    monte_carlo_equity(
                        self._HERO, self._BOARD, bad,
                        max_samples=64, seed=0,
                    )

        class _SubRange(Range):
            pass

        with self.assertRaises(TypeError):
            monte_carlo_equity(
                self._HERO, self._BOARD, _SubRange(), max_samples=64, seed=0,
            )

    def test_n13_zero_live_mass_family(self):
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                self._HERO, self._BOARD, Range(), max_samples=64, seed=0,
            )
        # Total mass 1 > 0, but both weighted combos touch known cards
        # (dead 9c / hero Ah): the total LIVE mass is exactly 0.
        rng = (
            Range()
            .set_weight(_pair("8d", "9c"), Fraction(1, 2))
            .set_weight(_pair("Ah", "8d"), Fraction(1, 2))
        )
        with self.assertRaisesRegex(
            ValueError, "opponent range has no mass on live combos"
        ):
            monte_carlo_equity(
                self._HERO, self._BOARD, rng,
                dead_cards=_cards("9c"), max_samples=64, seed=0,
            )
        # Dead-saturated lattice: 44 dead cards leave a one-card live deck,
        # so the lattice is empty and every range has zero live mass.
        dead = _dead_excluding(
            "Ah", "Kd", "Qh", "Jh", "Th", "2c", "3c", "5c"
        )
        self.assertEqual(len(dead), 44)
        with self.assertRaises(ValueError):
            monte_carlo_equity(
                self._HERO, self._BOARD, self._positive_range(),
                dead_cards=dead, max_samples=64, seed=0,
            )

    # -- B14: scalar parameters ----------------------------------------------

    def test_n14_param_validation(self):
        for bad in (0, -1):
            with self.subTest(max_samples=bad):
                with self.assertRaises(ValueError):
                    monte_carlo_equity(
                        self._HERO, self._BOARD, self._positive_range(),
                        max_samples=bad, seed=0,
                    )
        for bad in ("64", 64.0, None):
            with self.subTest(max_samples=bad):
                with self.assertRaises(TypeError):
                    monte_carlo_equity(
                        self._HERO, self._BOARD, self._positive_range(),
                        max_samples=bad, seed=0,
                    )
        for bad in (0, -0.1):
            with self.subTest(target_se=bad):
                with self.assertRaises(ValueError):
                    monte_carlo_equity(
                        self._HERO, self._BOARD, self._positive_range(),
                        max_samples=64, target_se=bad, seed=0,
                    )
        with self.assertRaises(TypeError):
            monte_carlo_equity(
                self._HERO, self._BOARD, self._positive_range(),
                max_samples=64, target_se="0.1", seed=0,
            )
        # target_se=None is legal and runs to the caller budget.
        ok = monte_carlo_equity(
            self._HERO, self._BOARD, self._positive_range(),
            max_samples=64, target_se=None, seed=0,
        )
        self.assertEqual(ok.samples_drawn, 64)
        for bad in (0, 1, -0.5, 1.5):
            with self.subTest(confidence_level=bad):
                with self.assertRaises(ValueError):
                    monte_carlo_equity(
                        self._HERO, self._BOARD, self._positive_range(),
                        max_samples=64, confidence_level=bad, seed=0,
                    )
        with self.assertRaises(TypeError):
            monte_carlo_equity(
                self._HERO, self._BOARD, self._positive_range(),
                max_samples=64, confidence_level="0.95", seed=0,
            )
        for bad in ("5", 2.5):
            with self.subTest(seed=bad):
                with self.assertRaises(TypeError):
                    monte_carlo_equity(
                        self._HERO, self._BOARD, self._positive_range(),
                        max_samples=64, seed=bad,
                    )
        # Negative int seeds are legal and fully reproducible.
        first = monte_carlo_equity(
            self._HERO, self._BOARD, self._positive_range(),
            max_samples=64, seed=-5,
        )
        second = monte_carlo_equity(
            self._HERO, self._BOARD, self._positive_range(),
            max_samples=64, seed=-5,
        )
        self.assertEqual(first, second)
        self.assertEqual(first.seed, -5)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
