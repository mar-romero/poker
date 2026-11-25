"""Behavior-defining tests for the postflop statistic catalog (R2, TDD).

Task POKER-STATS-POSTFLOP-001 (risk R2, important_calculation). Two-phase
lazy-import RED design (mirrors tests/stats/test_preflop_catalog.py): there
are NO module-level imports of ``poker.stats.catalog``; ``setUp`` reaches the
catalog layer through ``importlib.import_module`` calls. Phase A therefore
fails per test with zero collection errors; GREEN provides the real module.

Oracle (hand-derived from the planner PIN SHEET P1-P9; every expected
(successes, opportunities) pair is hand-derived and asserted exactly;
fixtures are replay-legality-verified against ``StateEngine.replay`` BEFORE
totals are asserted — fixture bugs fix the fixture, never the rule):

* Combined registry: 49 stat ids in fixed order = the 6 pinned definitions
  (by identity from ``poker.stats.definitions``) + the 17 preflop catalog
  definitions (by identity from ``poker.stats.catalog.preflop``) + 26 NEW
  postflop definitions under ``POSTFLOP_DEFINITIONS_VERSION = '1.0.0'``;
  no id collisions; every definition machine-readable via
  ``postflop_definitions_to_dict``; the postflop predicate vocabulary is
  CLOSED (preflop keys plus exactly 7 new keys) and pinned by tests.
* Golden fixtures (per street batch, resumable): flop F-H*, turn T-H*,
  river R-H*, showdown S-H*, aggression-factor A-H1. Each carries
  hand-derived exact totals AND exact dimension strings (in_position,
  pot_type, sizing, heads_up).
* Hand-level showdown matches (one OpportunityMatch per eligible player;
  HAND_LEVEL_ANCHOR: action_index = index of the hand's LAST non-POST
  action, street = that action's street — the last street with a decision;
  heads_up = dealt-in count == 2) are asserted with their anchors.
* D5 granularity: one decision point may carry several stat matches but
  never two matches of the SAME stat_id at one decision point (hand-level
  matches anchor per PLAYER at the shared hand anchor, so the dedupe key
  includes the actor).
* ``wwsf``/``wsd`` emit ZERO matches in pure replay (outcome_available is
  always False; fail-closed no-sample — raw_rate None, never 0%).
"""

from __future__ import annotations

import dataclasses
import importlib
import importlib.util
import json
import os
import re
import unittest

from poker.domain.game import (
    Action,
    ActionKind,
    AmountSemantics,
    BlindAnteConfig,
    Player,
    Seat,
    Street,
    TableMetadata,
)
from poker.domain.money import Chips
from poker.engine.state import StateEngine
from tests.domain.test_pots import _check, _fold, _post, _total_to

_PROV = "test:stats:postflop-catalog"


# ---------------------------------------------------------------------------
# Action builders (canonical game.Action instances; _post/_total_to/_fold/
# _check shared from tests.domain.test_pots per the test_state_machine pin)
# ---------------------------------------------------------------------------


def _call_total(actor, total, seq, street=Street.PREFLOP):
    return Action(
        actor,
        street,
        ActionKind.CALL,
        Chips(total),
        AmountSemantics.TOTAL_TO,
        seq,
        _PROV,
    )


def _bet_added(actor, amount, seq, street=Street.FLOP):
    return Action(
        actor, street, ActionKind.BET, Chips(amount), AmountSemantics.ADDED, seq, _PROV
    )


# ---------------------------------------------------------------------------
# Golden fixtures (all engine-legal; replay-verified before totals asserted)
# Populated per street batch (Steps 2/4/5/6/7); see FIXTURES below.
# ---------------------------------------------------------------------------


def _make_table(names, stacks, sb=5, bb=10):
    """3-max: seats 2=BTN, 3=SB, 4=BB; heads-up is seats 2=BTN, 3=BB."""
    players = tuple(Player(name, Chips(stack)) for name, stack in zip(names, stacks))
    seats = tuple(Seat(2 + index) for index in range(len(names)))
    blinds = BlindAnteConfig(Chips(sb), Chips(bb), Chips(0))
    return TableMetadata(players, seats, blinds)


_P3 = ("Btn", "Sb", "Bb")
_P2 = ("Btn", "Bb")  # heads-up: seats 2=BTN(=SB), 3=BB
_POSTS2 = (_post("Btn", 5, 0), _post("Bb", 10, 1))
_POSTS3 = (_post("Sb", 5, 0), _post("Bb", 10, 1))


def _fixtures():
    return {
        # F-H1 [3max, stacks 200]: BTN open 30, SB fold, BB cold-call;
        # flop: BB check, BTN c-bet 10, BB FOLD (fold_to_cbet continuity).
        "F-H1": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _fold("Bb", 7, Street.FLOP),
            ),
        ),
        # F-H1C [3max]: same preflop/flop line, BB CALLS the c-bet.
        "F-H1C": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
            ),
        ),
        # F-H1R [3max]: same preflop/flop line, BB CHECK-RAISES the c-bet
        # to 40, BTN folds (flop_check_raise success; negative: BTN's fold
        # is at rc == 2 and matches no flop response stat).
        "F-H1R": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _total_to("Bb", 130, 7, Street.FLOP),
                _fold("Btn", 8, Street.FLOP),
            ),
        ),
        # F-H2 [3max]: BTN open 30, SB fold, BB call; flop: BB DONK bet 20
        # (first flop actor), BTN folds facing the donk (fold_to_donk keyed
        # to the aggressor; the donk bettor is NOT the aggressor).
        "F-H2": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _bet_added("Bb", 20, 5),
                _fold("Btn", 6, Street.FLOP),
            ),
        ),
        # F-H2C [3max]: donk line, BTN CALLS the donk.
        "F-H2C": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _bet_added("Bb", 20, 5),
                _call_total("Btn", 20, 6, Street.FLOP),
            ),
        ),
        # F-H2R [3max]: donk line, BTN RAISES the donk to 60 (negative: a
        # raise WITHOUT a prior flop check matches no flop_check_raise).
        "F-H2R": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _bet_added("Bb", 20, 5),
                _total_to("Btn", 60, 6, Street.FLOP),
            ),
        ),
        # F-H3 [3max, three active postflop]: BTN open 30, SB call, BB call;
        # flop: SB check, BB check, BTN bets 20 (stab, multiway), SB fold,
        # BB fold. Negative: the FIRST flop actors (SB/BB checks) are never
        # stab opportunities (no prior same-street actions); BB's check IS a
        # second donk opportunity (aggressor exists and is active).
        "F-H3": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _call_total("Sb", 30, 3),
                _call_total("Bb", 30, 4),
                _check("Sb", 5, Street.FLOP),
                _check("Bb", 6, Street.FLOP),
                _bet_added("Btn", 20, 7),
                _fold("Sb", 8, Street.FLOP),
                _fold("Bb", 9, Street.FLOP),
            ),
        ),
        # F-H5 [3max, limped pot]: BTN limp, SB complete, BB check; flop:
        # SB check, BB bets 15 (checked-to stab; NO c-bet/donk opportunities
        # without a preflop aggressor), BTN fold, SB fold.
        "F-H5": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _call_total("Btn", 10, 2),
                _call_total("Sb", 10, 3),
                _check("Bb", 4),
                _check("Sb", 5, Street.FLOP),
                _bet_added("Bb", 15, 6),
                _fold("Btn", 7, Street.FLOP),
                _fold("Sb", 8, Street.FLOP),
            ),
        ),
        # T-H1 [3max]: BTN open 30, SB fold, BB call; flop: BB check,
        # BTN CHECKS BACK (flop ended checked through); turn: BB check,
        # BTN bets 30 (delayed c-bet success; BB's turn check is a failed
        # turn_probe attempt; the flop had no aggressor so no barrel).
        "T-H1": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _check("Btn", 6, Street.FLOP),
                _check("Bb", 7, Street.TURN),
                _bet_added("Btn", 30, 8, Street.TURN),
            ),
        ),
        # T-H1N [3max]: BTN open 30, SB fold, BB call; flop: BB check,
        # BTN c-bet 10, BB call; turn: BB check, BTN bets 20. NEGATIVE: the
        # flop was NOT checked through, so no delayed c-bet and no probe;
        # BTN is the flop aggressor, so the turn bet IS a barrel.
        "T-H1N": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 20, 9, Street.TURN),
            ),
        ),
        # T-H2 [3max, limped pot]: BTN limp, SB complete, BB check; flop:
        # SB check, BB check, BTN check (checked through); turn: SB bet 15,
        # BB fold, BTN fold. NEGATIVE: a limped pot has no preflop final
        # aggressor, so the turn bet matches no delayed-cbet/probe/barrel
        # opportunity at all.
        "T-H2": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _call_total("Btn", 10, 2),
                _call_total("Sb", 10, 3),
                _check("Bb", 4),
                _check("Sb", 5, Street.FLOP),
                _check("Bb", 6, Street.FLOP),
                _check("Btn", 7, Street.FLOP),
                _bet_added("Sb", 15, 8, Street.TURN),
                _fold("Bb", 9, Street.TURN),
                _fold("Btn", 10, Street.TURN),
            ),
        ),
        # T-H2P [3max]: BTN open 30, SB fold, BB call; flop: BB check,
        # BTN checks back; turn: BB bets 20 (probe success vs the preflop
        # aggressor), BTN folds.
        "T-H2P": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _check("Btn", 6, Street.FLOP),
                _bet_added("Bb", 20, 7, Street.TURN),
                _fold("Btn", 8, Street.TURN),
            ),
        ),
        # T-H3 [3max]: BTN open 30, SB fold, BB call; flop: BB check,
        # BTN c-bet 10, BB call; turn: BB check, BTN bets 30 (barrel keyed
        # to the flop aggressor), BB FOLDS facing the barrel.
        "T-H3": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _fold("Bb", 10, Street.TURN),
            ),
        ),
        # T-H3C [3max]: barrel line, BB CALLS the turn barrel.
        "T-H3C": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
            ),
        ),
        # T-H3R [3max]: barrel line, BB RAISES the turn barrel to 90.
        "T-H3R": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _total_to("Bb", 90, 10, Street.TURN),
            ),
        ),
        # T-H3N [3max, three active postflop]: BTN open 30, SB call, BB call;
        # flop: SB check, BB check, BTN c-bet 10, SB call, BB call; turn:
        # SB check, BB bets 25, BTN fold, SB fold. NEGATIVE: the turn bet is
        # by a NON-flop-aggressor (BB), so it matches no barrel family stat
        # and the folds facing it match no barrel response.
        "T-H3N": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _call_total("Sb", 30, 3),
                _call_total("Bb", 30, 4),
                _check("Sb", 5, Street.FLOP),
                _check("Bb", 6, Street.FLOP),
                _bet_added("Btn", 10, 7),
                _call_total("Sb", 10, 8, Street.FLOP),
                _call_total("Bb", 10, 9, Street.FLOP),
                _check("Sb", 10, Street.TURN),
                _bet_added("Bb", 25, 11, Street.TURN),
                _fold("Btn", 12, Street.TURN),
                _fold("Sb", 13, Street.TURN),
            ),
        ),
        # R-H1 [3max]: BTN open 30, SB fold, BB call; flop: BB check,
        # BTN c-bet 10, BB call; turn: BB check, BTN bets 30, BB call;
        # river: BB check, BTN bets 50 (triple-barrel success).
        "R-H1": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
                _check("Bb", 11, Street.RIVER),
                _bet_added("Btn", 50, 12, Street.RIVER),
            ),
        ),
        # R-H1N [3max]: same line but BTN CHECKS the turn (missed barrel);
        # river: BB check, BTN bets 50. NEGATIVE: a flop aggressor who
        # missed the turn bet matches no river_triple_barrel.
        "R-H1N": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _check("Btn", 9, Street.TURN),
                _check("Bb", 10, Street.RIVER),
                _bet_added("Btn", 50, 11, Street.RIVER),
            ),
        ),
        # R-H2 [3max]: ... river: BB check, BTN bets 50, BB FOLDS facing the
        # river bet (fold_to_river_bet; unkeyed to the earlier-street line).
        "R-H2": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
                _check("Bb", 11, Street.RIVER),
                _bet_added("Btn", 50, 12, Street.RIVER),
                _fold("Bb", 13, Street.RIVER),
            ),
        ),
        # R-H2C [3max]: river line, BB CALLS the river bet.
        "R-H2C": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
                _check("Bb", 11, Street.RIVER),
                _bet_added("Btn", 50, 12, Street.RIVER),
                _call_total("Bb", 50, 13, Street.RIVER),
            ),
        ),
        # R-H2R [3max]: river line, BB RAISES the river bet to 130 (within
        # his 140 remaining), BTN folds (rc == 2 matches no river response).
        "R-H2R": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
                _check("Bb", 11, Street.RIVER),
                _bet_added("Btn", 50, 12, Street.RIVER),
                _total_to("Bb", 130, 13, Street.RIVER),
                _fold("Btn", 14, Street.RIVER),
            ),
        ),
        # R-H3 [3max]: BTN open 30, SB fold, BB call; flop: BB check,
        # BTN c-bet 10, BB call; turn: BB check, BTN bets 30, BB call;
        # river: BB check, BTN CHECKS (frequency family across three
        # streets; BTN's river check is a failed triple-barrel attempt).
        "R-H3": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
                _check("Bb", 11, Street.RIVER),
                _check("Btn", 12, Street.RIVER),
            ),
        ),
        # A-H1 [3max AF]: BTN open 30, SB fold, BB call; flop: BB check,
        # BTN bets 10, BB call; turn: BB check, BTN checks back; river:
        # BB bets 25, BTN calls. BTN: 1 bet + 1 call -> AF 1.0; BB: 1 call
        # + 1 bet -> AF 1.0; SB: no postflop actions -> AF None.
        "A-H1": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _check("Btn", 9, Street.TURN),
                _bet_added("Bb", 25, 10, Street.RIVER),
                _call_total("Btn", 25, 11, Street.RIVER),
            ),
        ),
        # S-H1 [3max showdown]: BTN open 30, SB fold, BB call; flop: BB
        # check, BTN c-bet 10, BB call; turn: BB check, BTN bets 30, BB
        # call; river: BB check, BTN bets 50, BB call. Two players reach
        # showdown (>= 2 never-folded at hand end): saw_flop + wtsd
        # hand-level matches with HAND_LEVEL_ANCHOR at index 13 (RIVER).
        "S-H1": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
                _check("Bb", 11, Street.RIVER),
                _bet_added("Btn", 50, 12, Street.RIVER),
                _call_total("Bb", 50, 13, Street.RIVER),
            ),
        ),
        # S-H2 [3max river-fold ending]: same line but BB FOLDS facing the
        # river bet. The folder AND the remaining player get NO wtsd
        # success (only 1 player never folded at hand end; no showdown).
        "S-H2": (
            _make_table(_P3, (200, 200, 200)),
            2,
            _POSTS3
            + (
                _total_to("Btn", 30, 2),
                _fold("Sb", 3),
                _call_total("Bb", 30, 4),
                _check("Bb", 5, Street.FLOP),
                _bet_added("Btn", 10, 6),
                _call_total("Bb", 10, 7, Street.FLOP),
                _check("Bb", 8, Street.TURN),
                _bet_added("Btn", 30, 9, Street.TURN),
                _call_total("Bb", 30, 10, Street.TURN),
                _check("Bb", 11, Street.RIVER),
                _bet_added("Btn", 50, 12, Street.RIVER),
                _fold("Bb", 13, Street.RIVER),
            ),
        ),
        # S-H3 [heads-up preflop all-in runout]: BTN shoves all-in to 200,
        # BB calls all-in. No postflop decisions exist, yet both players
        # saw the flop (mechanical no-preflop-fold rule) and went to
        # showdown; HAND_LEVEL_ANCHOR: last non-POST action index 3,
        # street PREFLOP.
        "S-H3": (
            _make_table(_P2, (200, 200)),
            2,
            _POSTS2 + (_total_to("Btn", 200, 2), _call_total("Bb", 200, 3)),
        ),
        # S-H4 [heads-up preflop fold]: BTN folds preflop, BB collects.
        # The folder carries a FAILED saw_flop opportunity (mechanical
        # no-preflop-fold rule), BB a success; nobody goes to showdown.
        "S-H4": (
            _make_table(_P2, (200, 200)),
            2,
            _POSTS2 + (_fold("Btn", 2),),
        ),
    }


FIXTURES = _fixtures()

_PINNED_IDS = (
    "three_bet",
    "fold_to_three_bet",
    "cbet",
    "fold_to_cbet",
    "steal",
    "bb_defense",
)
_PREFLOP_CATALOG_IDS = (
    "vpip",
    "pfr",
    "rfi",
    "open_limp",
    "sb_complete",
    "over_limp",
    "iso_raise",
    "fold_to_iso",
    "call_to_iso",
    "cold_call",
    "four_bet",
    "five_bet",
    "fold_to_four_bet",
    "call_to_four_bet",
    "squeeze",
    "fold_to_squeeze",
    "call_to_squeeze",
)
_POSTFLOP_IDS = (
    # flop (Step 2 batch)
    "donk_bet",
    "fold_to_donk",
    "call_to_donk",
    "raise_to_donk",
    "flop_stab",
    "flop_check_raise",
    "call_to_cbet",
    "raise_to_cbet",
    # turn (Step 4 batch)
    "delayed_cbet",
    "turn_probe",
    "turn_barrel",
    "fold_to_turn_barrel",
    "call_to_turn_barrel",
    "raise_to_turn_barrel",
    # river (Step 5 batch)
    "river_triple_barrel",
    "fold_to_river_bet",
    "call_to_river_bet",
    "raise_to_river_bet",
    # frequency family (Step 5 batch)
    "bet_freq",
    "raise_freq",
    "call_freq",
    "fold_freq",
    # showdown / outcome (Step 6 batch)
    "saw_flop",
    "wtsd",
    "wwsf",
    "wsd",
)
_ALL_IDS = _PINNED_IDS + _PREFLOP_CATALOG_IDS + _POSTFLOP_IDS
assert len(_ALL_IDS) == 49

_POSTFLOP_PREDICATE_VOCABULARY = frozenset(
    {
        # preflop predicate keys (closed vocabulary of catalog.preflop)
        "street",
        "same_street_raise_count_before",
        "same_street_call_count_before",
        "same_street_call_count_min",
        "position_in",
        "actor_position",
        "first_preflop_decision",
        "actor_is",
        "street_bettor_is",
        "actor_is_not",
        # exactly the 7 new postflop keys (planner P1)
        "actor_checked_this_street",
        "flop_ended_checked_through",
        "actor_is_last_street_aggressor",
        "dealt_in",
        "never_folded",
        "hand_level",
        "outcome_available",
    }
)

_POSTFLOP_DIMENSION_VOCABULARY = frozenset(
    {
        "position",
        "opener_position",
        "heads_up",  # carried by the pinned/preflop dimension tuples; the
        # postflop matches expose it as the dedicated field instead
        "in_position",
        "pot_type",
        "sizing",
    }
)

_SUCCESS_ACTION_VOCABULARY = frozenset(
    {"FOLD", "CALL", "RAISE", "BET", "CHECK", "WON"}
)

_HAND_LEVEL_IDS = frozenset({"saw_flop", "wtsd", "wwsf", "wsd"})


class PostflopCatalogTestBase(unittest.TestCase):
    """Lazy-import setUp (Phase A: ModuleNotFoundError per test; GREEN: the
    real module) + fixture accessors that replay-verify BEFORE totals are
    asserted."""

    def setUp(self):
        self.catalog = importlib.import_module("poker.stats.catalog.postflop")
        self.opportunity = importlib.import_module("poker.stats.opportunity")
        self.definitions = importlib.import_module("poker.stats.definitions")
        self.preflop = importlib.import_module("poker.stats.catalog.preflop")

    def _replay_verified(self, name):
        """Replay the fixture FIRST (fixture bugs fix the fixture)."""
        table, button_seat, actions = FIXTURES[name]
        snapshots, _result = StateEngine.replay(
            table, table.blinds, actions, button_seat=button_seat
        )
        self.assertTrue(snapshots, "%s produced no snapshots" % (name,))
        return table, button_seat, actions

    def _evaluate(self, name):
        table, button_seat, actions = self._replay_verified(name)
        return self.catalog.evaluate_postflop_hand(
            table, table.blinds, actions, button_seat=button_seat
        )

    def _counts(self, name):
        return self._evaluate(name).count_by_stat()

    def _matches(self, name, stat_id):
        return [
            match
            for match in self._evaluate(name).matches
            if match.stat_id == stat_id
        ]

    def _assert_totals(self, name, expected):
        """expected: {stat_id: (successes, opportunities)} — exact pairs."""
        counts = self._counts(name)
        for stat_id, (successes, opportunities) in expected.items():
            self.assertEqual(
                counts[stat_id],
                self.opportunity.StatCount(stat_id, successes, opportunities),
                "%s/%s" % (name, stat_id),
            )


class GoldenFlopCbetTests(PostflopCatalogTestBase):
    """Flop c-bet response family: call_to_cbet / raise_to_cbet (the frozen
    fold_to_cbet stays the FOLD twin, reused by identity)."""

    def test_F01_cbet_fold_response_F_H1(self):
        self._assert_totals(
            "F-H1",
            {
                "steal": (1, 1),
                "three_bet": (0, 2),
                "fold_to_three_bet": (1, 2),
                "bb_defense": (1, 1),
                "cbet": (1, 1),
                "fold_to_cbet": (1, 1),
                "donk_bet": (0, 1),
                "fold_to_donk": (0, 0),
                "call_to_donk": (0, 0),
                "raise_to_donk": (0, 0),
                "flop_stab": (1, 1),
                "flop_check_raise": (0, 1),
                "call_to_cbet": (0, 1),
                "raise_to_cbet": (0, 1),
            },
        )
        stab = self._matches("F-H1", "flop_stab")[0]
        self.assertTrue(stab.succeeded)
        self.assertEqual(stab.action_index, 6)  # BTN's c-bet
        self.assertEqual(stab.street, Street.FLOP)
        self.assertTrue(stab.heads_up)  # SB folded preflop
        self.assertEqual(
            dict(stab.dimensions),
            {
                "position": "BTN",
                "in_position": "NA",  # no unique reference opponent
                "pot_type": "single-raised",
                "sizing": "small",  # 10 into 65
            },
        )
        donk = self._matches("F-H1", "donk_bet")[0]
        self.assertFalse(donk.succeeded)  # BB checked, never a donk success
        self.assertEqual(donk.action_index, 5)
        self.assertEqual(
            dict(donk.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",  # BB acts before the preflop aggressor
                "pot_type": "single-raised",
                "sizing": "check",
            },
        )
        call_cbet = self._matches("F-H1", "call_to_cbet")[0]
        self.assertFalse(call_cbet.succeeded)  # BB folded, not called
        self.assertEqual(call_cbet.action_index, 7)
        self.assertEqual(
            dict(call_cbet.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",  # vs the street bettor (BTN)
                "pot_type": "single-raised",
                "sizing": "small",  # the FACED 10 bet into 65
            },
        )
        raise_cbet = self._matches("F-H1", "raise_to_cbet")[0]
        self.assertFalse(raise_cbet.succeeded)
        self.assertEqual(raise_cbet.action_index, 7)

    def test_F02_cbet_call_response_F_H1C(self):
        self._assert_totals(
            "F-H1C",
            {
                "cbet": (1, 1),
                "fold_to_cbet": (0, 1),  # the frozen FOLD twin: a failed
                # opportunity (BB called instead of folding)
                "donk_bet": (0, 1),
                "fold_to_donk": (0, 0),
                "call_to_donk": (0, 0),
                "raise_to_donk": (0, 0),
                "flop_stab": (1, 1),
                "flop_check_raise": (0, 1),
                "call_to_cbet": (1, 1),
                "raise_to_cbet": (0, 1),
            },
        )
        call_cbet = [
            match for match in self._matches("F-H1C", "call_to_cbet") if match.succeeded
        ][0]
        self.assertEqual(call_cbet.action_index, 7)
        self.assertEqual(
            dict(call_cbet.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",
                "pot_type": "single-raised",
                "sizing": "small",
            },
        )

    def test_F03_cbet_raise_response_F_H1R(self):
        self._assert_totals(
            "F-H1R",
            {
                "cbet": (1, 1),
                "fold_to_cbet": (0, 1),  # frozen FOLD twin: failed
                # opportunity (BB raised instead of folding); BTN's fold is
                # at rc == 2 and matches nothing
                "donk_bet": (0, 1),
                "fold_to_donk": (0, 0),
                "call_to_donk": (0, 0),
                "raise_to_donk": (0, 0),
                "flop_stab": (1, 1),
                "flop_check_raise": (1, 1),
                "call_to_cbet": (0, 1),
                "raise_to_cbet": (1, 1),
            },
        )
        raise_cbet = [
            match for match in self._matches("F-H1R", "raise_to_cbet") if match.succeeded
        ][0]
        self.assertEqual(raise_cbet.action_index, 7)
        self.assertEqual(
            dict(raise_cbet.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",
                "pot_type": "single-raised",
                "sizing": "small",  # the FACED bet's bucket, not the raise's
            },
        )
        check_raise = [
            match
            for match in self._matches("F-H1R", "flop_check_raise")
            if match.succeeded
        ][0]
        self.assertEqual(check_raise.action_index, 7)
        self.assertEqual(
            dict(check_raise.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",
                "pot_type": "single-raised",
                "sizing": "overbet",  # own raise: 130 into 75 -> 1733 permille
            },
        )
        # NEGATIVE: BTN's fold faces rc == 2 (after the check-raise) and
        # matches NO flop response statistic (only the frequency family
        # matches his two decisions).
        btn_indices = {
            match.action_index
            for match in self._evaluate("F-H1R").matches
            if match.actor == "Btn" and match.street is Street.FLOP
        }
        self.assertEqual(btn_indices, {6, 8})


class GoldenFlopDonkTests(PostflopCatalogTestBase):
    """Donk family: the flop bettor is NOT the preflop final aggressor."""

    def test_F04_donk_fold_response_F_H2(self):
        self._assert_totals(
            "F-H2",
            {
                "cbet": (0, 0),  # the aggressor folded facing the donk
                "fold_to_cbet": (0, 0),  # donk excluded from fold_to_cbet
                "call_to_cbet": (0, 0),
                "raise_to_cbet": (0, 0),
                "donk_bet": (1, 1),
                "fold_to_donk": (1, 1),
                "call_to_donk": (0, 1),  # failed opportunities at BTN's fold
                "raise_to_donk": (0, 1),
                "flop_stab": (0, 0),  # first flop actor is never a stab
                "flop_check_raise": (0, 0),  # BTN never checked this street
            },
        )
        donk = self._matches("F-H2", "donk_bet")[0]
        self.assertTrue(donk.succeeded)
        self.assertEqual(donk.action_index, 5)
        self.assertEqual(
            dict(donk.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",  # vs the preflop final aggressor (BTN)
                "pot_type": "single-raised",
                "sizing": "small",  # 20 into 65
            },
        )
        fold_donk = self._matches("F-H2", "fold_to_donk")[0]
        self.assertTrue(fold_donk.succeeded)
        self.assertEqual(fold_donk.action_index, 6)
        self.assertEqual(
            dict(fold_donk.dimensions),
            {
                "position": "BTN",
                "in_position": "IP",  # vs the street bettor (BB)
                "pot_type": "single-raised",
                "sizing": "small",  # the FACED donk's bucket
            },
        )

    def test_F05_donk_call_response_F_H2C(self):
        self._assert_totals(
            "F-H2C",
            {
                "cbet": (0, 0),
                "fold_to_cbet": (0, 0),
                "donk_bet": (1, 1),
                "fold_to_donk": (0, 1),
                "call_to_donk": (1, 1),
                "raise_to_donk": (0, 1),
            },
        )
        call_donk = [
            match for match in self._matches("F-H2C", "call_to_donk") if match.succeeded
        ][0]
        self.assertEqual(call_donk.action_index, 6)
        self.assertEqual(
            dict(call_donk.dimensions),
            {"position": "BTN", "in_position": "IP", "pot_type": "single-raised",
             "sizing": "small"},
        )

    def test_F06_donk_raise_response_F_H2R(self):
        self._assert_totals(
            "F-H2R",
            {
                "cbet": (0, 0),
                "fold_to_cbet": (0, 0),
                "donk_bet": (1, 1),
                "fold_to_donk": (0, 1),
                "call_to_donk": (0, 1),
                "raise_to_donk": (1, 1),
                "flop_check_raise": (0, 0),  # raise WITHOUT a prior check
            },
        )
        raise_donk = [
            match for match in self._matches("F-H2R", "raise_to_donk")
            if match.succeeded
        ][0]
        self.assertEqual(raise_donk.action_index, 6)
        self.assertEqual(
            dict(raise_donk.dimensions),
            {"position": "BTN", "in_position": "IP", "pot_type": "single-raised",
             "sizing": "small"},
        )


class GoldenFlopStabTests(PostflopCatalogTestBase):
    """Checked-to flop bets (stab); first flop actor never a stab."""

    def test_F07_stab_multiway_F_H3(self):
        self._assert_totals(
            "F-H3",
            {
                "cbet": (1, 1),
                "fold_to_cbet": (2, 2),
                "call_to_cbet": (0, 2),
                "raise_to_cbet": (0, 2),
                "donk_bet": (0, 2),  # SB AND BB checks are donk opportunities
                "fold_to_donk": (0, 0),  # the aggressor IS the bettor
                "call_to_donk": (0, 0),
                "raise_to_donk": (0, 0),
                "flop_stab": (1, 2),  # BB's check (prior [SB check]) is a
                # failed stab opportunity; SB's check is the first flop
                # action and never a stab opportunity
                "flop_check_raise": (0, 2),
            },
        )
        stabs = self._matches("F-H3", "flop_stab")
        stab = [match for match in stabs if match.succeeded][0]
        self.assertEqual(len(stabs), 2)
        self.assertEqual(stab.action_index, 7)  # BTN's checked-to bet
        self.assertFalse(stab.heads_up)  # three active at BTN's decision
        self.assertEqual(
            dict(stab.dimensions),
            {"position": "BTN", "in_position": "NA", "pot_type": "single-raised",
             "sizing": "small"},  # 20 into 90
        )
        donks = self._matches("F-H3", "donk_bet")
        self.assertEqual(
            sorted(match.action_index for match in donks), [5, 6]
        )  # NEGATIVE: the first flop actor (SB, index 5) is an opportunity,
        # never a stab; BB's check (index 6) likewise.
        for match in donks:
            self.assertFalse(match.succeeded)

    def test_F08_limped_pot_no_aggressor_F_H5(self):
        self._assert_totals(
            "F-H5",
            {
                "cbet": (0, 0),  # limped pot: no c-bet opportunities
                "fold_to_cbet": (0, 0),
                "call_to_cbet": (0, 0),
                "raise_to_cbet": (0, 0),
                "donk_bet": (0, 0),  # no donk without a preflop aggressor
                "fold_to_donk": (0, 0),
                "call_to_donk": (0, 0),
                "raise_to_donk": (0, 0),
                "flop_stab": (1, 1),  # BB's checked-to bet is still a stab
                "flop_check_raise": (0, 1),
            },
        )
        stab = self._matches("F-H5", "flop_stab")[0]
        self.assertEqual(stab.action_index, 6)  # BB's bet (SB checked first)
        self.assertEqual(
            dict(stab.dimensions),
            {"position": "BB", "in_position": "NA", "pot_type": "limped",
             "sizing": "small"},  # 15 into 30
        )
        check_raise = self._matches("F-H5", "flop_check_raise")[0]
        self.assertFalse(check_raise.succeeded)  # SB folded after checking
        self.assertEqual(check_raise.action_index, 8)


class GoldenTurnTests(PostflopCatalogTestBase):
    """Turn family: delayed_cbet / turn_probe keyed to the preflop final
    aggressor and the flop-checked-through line fact; turn_barrel + response
    family keyed to the flop's last aggressor."""

    def test_T01_delayed_cbet_T_H1(self):
        self._assert_totals(
            "T-H1",
            {
                "delayed_cbet": (1, 1),
                "turn_probe": (0, 1),  # BB's turn check: failed attempt
                "turn_barrel": (0, 0),  # no flop aggressor to key to
                "fold_to_turn_barrel": (0, 0),
                "call_to_turn_barrel": (0, 0),
                "raise_to_turn_barrel": (0, 0),
                "cbet": (0, 1),  # BTN's flop check-back: failed c-bet attempt
                "flop_stab": (0, 1),  # BTN's checked-back check
                "donk_bet": (0, 1),
                "flop_check_raise": (0, 0),
                "call_to_cbet": (0, 0),
                "raise_to_cbet": (0, 0),
                "fold_to_cbet": (0, 0),
            },
        )
        delayed = self._matches("T-H1", "delayed_cbet")[0]
        self.assertTrue(delayed.succeeded)
        self.assertEqual(delayed.action_index, 8)  # BTN's turn bet
        self.assertEqual(delayed.street, Street.TURN)
        self.assertTrue(delayed.heads_up)
        self.assertEqual(
            dict(delayed.dimensions),
            {
                "position": "BTN",
                "in_position": "NA",  # reference IS the actor (documented)
                "pot_type": "single-raised",
                "sizing": "small",  # 30 into 65
            },
        )
        probe = self._matches("T-H1", "turn_probe")[0]
        self.assertFalse(probe.succeeded)
        self.assertEqual(probe.action_index, 7)  # BB's turn check

    def test_T02_barrel_after_flop_bet_T_H1N(self):
        self._assert_totals(
            "T-H1N",
            {
                "delayed_cbet": (0, 0),  # NEGATIVE: flop had a c-bet
                "turn_probe": (0, 0),  # NEGATIVE: flop not checked through
                "turn_barrel": (1, 1),  # BTN is the flop's last aggressor
                "fold_to_turn_barrel": (0, 0),
                "call_to_turn_barrel": (0, 0),
                "raise_to_turn_barrel": (0, 0),
                "cbet": (1, 1),
                "call_to_cbet": (1, 1),
                "raise_to_cbet": (0, 1),
                "fold_to_cbet": (0, 1),  # frozen FOLD twin: failed opportunity
                "flop_stab": (1, 1),
                "flop_check_raise": (0, 1),
                "donk_bet": (0, 1),
            },
        )
        barrel = self._matches("T-H1N", "turn_barrel")[0]
        self.assertTrue(barrel.succeeded)
        self.assertEqual(barrel.action_index, 9)
        self.assertEqual(
            dict(barrel.dimensions),
            {"position": "BTN", "in_position": "NA", "pot_type": "single-raised",
             "sizing": "small"},  # 20 into 85
        )

    def test_T03_limped_pot_no_probe_T_H2(self):
        self._assert_totals(
            "T-H2",
            {
                "delayed_cbet": (0, 0),
                "turn_probe": (0, 0),  # NEGATIVE: no preflop aggressor
                "turn_barrel": (0, 0),  # NEGATIVE: no flop aggressor
                "fold_to_turn_barrel": (0, 0),
                "call_to_turn_barrel": (0, 0),
                "raise_to_turn_barrel": (0, 0),
                "flop_stab": (0, 2),  # BB's and BTN's checked-back checks
                "donk_bet": (0, 0),
                "cbet": (0, 0),
            },
        )

    def test_T04_turn_probe_success_T_H2P(self):
        self._assert_totals(
            "T-H2P",
            {
                "turn_probe": (1, 1),
                "delayed_cbet": (0, 0),  # BB is not the aggressor
                "turn_barrel": (0, 0),  # no flop aggressor
                "fold_to_turn_barrel": (0, 0),
                "call_to_turn_barrel": (0, 0),
                "raise_to_turn_barrel": (0, 0),
                "flop_stab": (0, 1),
                "donk_bet": (0, 1),
                "cbet": (0, 1),
            },
        )
        probe = self._matches("T-H2P", "turn_probe")[0]
        self.assertTrue(probe.succeeded)
        self.assertEqual(probe.action_index, 7)
        self.assertEqual(probe.street, Street.TURN)
        self.assertEqual(
            dict(probe.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",  # vs the preflop final aggressor (BTN)
                "pot_type": "single-raised",
                "sizing": "small",  # 20 into 65
            },
        )

    def test_T05_barrel_fold_response_T_H3(self):
        self._assert_totals(
            "T-H3",
            {
                "turn_barrel": (1, 1),
                "fold_to_turn_barrel": (1, 1),
                "call_to_turn_barrel": (0, 1),
                "raise_to_turn_barrel": (0, 1),
                "delayed_cbet": (0, 0),
                "turn_probe": (0, 0),
                "cbet": (1, 1),
                "call_to_cbet": (1, 1),
                "raise_to_cbet": (0, 1),
                "fold_to_cbet": (0, 1),  # frozen FOLD twin: failed opportunity
                "flop_stab": (1, 1),
                "flop_check_raise": (0, 1),
                "donk_bet": (0, 1),
            },
        )
        barrel = self._matches("T-H3", "turn_barrel")[0]
        self.assertTrue(barrel.succeeded)
        self.assertEqual(barrel.action_index, 9)
        fold_barrel = self._matches("T-H3", "fold_to_turn_barrel")[0]
        self.assertTrue(fold_barrel.succeeded)
        self.assertEqual(fold_barrel.action_index, 10)
        self.assertEqual(
            dict(fold_barrel.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",  # vs the turn street bettor (BTN)
                "pot_type": "single-raised",
                "sizing": "small",  # the FACED turn bet's bucket (30 into 85)
            },
        )

    def test_T06_barrel_call_response_T_H3C(self):
        self._assert_totals(
            "T-H3C",
            {
                "turn_barrel": (1, 1),
                "fold_to_turn_barrel": (0, 1),
                "call_to_turn_barrel": (1, 1),
                "raise_to_turn_barrel": (0, 1),
                "delayed_cbet": (0, 0),
                "turn_probe": (0, 0),
            },
        )
        call_barrel = [
            match
            for match in self._matches("T-H3C", "call_to_turn_barrel")
            if match.succeeded
        ][0]
        self.assertEqual(call_barrel.action_index, 10)
        self.assertEqual(
            dict(call_barrel.dimensions),
            {"position": "BB", "in_position": "OOP", "pot_type": "single-raised",
             "sizing": "small"},
        )

    def test_T07_barrel_raise_response_T_H3R(self):
        self._assert_totals(
            "T-H3R",
            {
                "turn_barrel": (1, 1),
                "fold_to_turn_barrel": (0, 1),
                "call_to_turn_barrel": (0, 1),
                "raise_to_turn_barrel": (1, 1),
                "delayed_cbet": (0, 0),
                "turn_probe": (0, 0),
            },
        )
        raise_barrel = [
            match
            for match in self._matches("T-H3R", "raise_to_turn_barrel")
            if match.succeeded
        ][0]
        self.assertEqual(raise_barrel.action_index, 10)
        self.assertEqual(
            dict(raise_barrel.dimensions),
            {"position": "BB", "in_position": "OOP", "pot_type": "single-raised",
             "sizing": "small"},  # the FACED bet, not BB's own raise
        )

    def test_T08_non_aggressor_turn_bet_negative_T_H3N(self):
        self._assert_totals(
            "T-H3N",
            {
                "turn_barrel": (0, 0),  # NEGATIVE: BB is not the flop
                # aggressor; SB's turn check is not a barrel attempt either
                "fold_to_turn_barrel": (0, 0),  # folds face a non-aggressor
                "call_to_turn_barrel": (0, 0),
                "raise_to_turn_barrel": (0, 0),
                "delayed_cbet": (0, 0),  # flop was NOT checked through
                "turn_probe": (0, 0),
                "cbet": (1, 1),
                "call_to_cbet": (2, 2),
                "raise_to_cbet": (0, 2),
                "fold_to_cbet": (0, 2),  # frozen FOLD twin: failed opportunities
                "flop_stab": (1, 2),
                "flop_check_raise": (0, 2),
                "donk_bet": (0, 2),
            },
        )


class GoldenRiverTests(PostflopCatalogTestBase):
    """River family: triple barrel keyed to BOTH flop and turn aggression;
    fold/call/raise vs river bet (unkeyed to the earlier-street line)."""

    def test_R01_triple_barrel_R_H1(self):
        self._assert_totals(
            "R-H1",
            {
                "river_triple_barrel": (1, 1),
                "fold_to_river_bet": (0, 0),
                "call_to_river_bet": (0, 0),
                "raise_to_river_bet": (0, 0),
                "turn_barrel": (1, 1),
                "call_to_turn_barrel": (1, 1),
                "fold_to_turn_barrel": (0, 1),
                "raise_to_turn_barrel": (0, 1),
                "delayed_cbet": (0, 0),
                "turn_probe": (0, 0),
                "cbet": (1, 1),
                "call_to_cbet": (1, 1),
                "raise_to_cbet": (0, 1),
                "fold_to_cbet": (0, 1),
                "flop_stab": (1, 1),
                "flop_check_raise": (0, 1),
                "donk_bet": (0, 1),
            },
        )
        triple = self._matches("R-H1", "river_triple_barrel")[0]
        self.assertTrue(triple.succeeded)
        self.assertEqual(triple.action_index, 12)  # BTN's river bet
        self.assertEqual(triple.street, Street.RIVER)
        self.assertEqual(
            dict(triple.dimensions),
            {
                "position": "BTN",
                "in_position": "NA",  # reference IS the actor (documented)
                "pot_type": "single-raised",
                "sizing": "small",  # 50 into 145
            },
        )

    def test_R02_missed_turn_bet_negative_R_H1N(self):
        self._assert_totals(
            "R-H1N",
            {
                "river_triple_barrel": (0, 0),  # NEGATIVE: missed turn bet
                "fold_to_river_bet": (0, 0),
                "call_to_river_bet": (0, 0),
                "raise_to_river_bet": (0, 0),
                "turn_barrel": (0, 1),  # BTN's turn check: failed attempt
                "call_to_turn_barrel": (0, 0),
                "turn_probe": (0, 0),
                "delayed_cbet": (0, 0),
                "cbet": (1, 1),
                "call_to_cbet": (1, 1),
            },
        )

    def test_R03_river_fold_R_H2(self):
        self._assert_totals(
            "R-H2",
            {
                "river_triple_barrel": (1, 1),
                "fold_to_river_bet": (1, 1),
                "call_to_river_bet": (0, 1),
                "raise_to_river_bet": (0, 1),
                "turn_barrel": (1, 1),
                "call_to_turn_barrel": (1, 1),
                "fold_to_turn_barrel": (0, 1),
                "raise_to_turn_barrel": (0, 1),
                "cbet": (1, 1),
                "call_to_cbet": (1, 1),
                "raise_to_cbet": (0, 1),
                "fold_to_cbet": (0, 1),
                "flop_stab": (1, 1),
                "flop_check_raise": (0, 1),
                "donk_bet": (0, 1),
            },
        )
        fold_river = self._matches("R-H2", "fold_to_river_bet")[0]
        self.assertTrue(fold_river.succeeded)
        self.assertEqual(fold_river.action_index, 13)
        self.assertEqual(
            dict(fold_river.dimensions),
            {
                "position": "BB",
                "in_position": "OOP",  # vs the river street bettor (BTN)
                "pot_type": "single-raised",
                "sizing": "small",  # the FACED river bet's bucket (50/145)
            },
        )

    def test_R04_river_call_R_H2C(self):
        self._assert_totals(
            "R-H2C",
            {
                "river_triple_barrel": (1, 1),
                "fold_to_river_bet": (0, 1),
                "call_to_river_bet": (1, 1),
                "raise_to_river_bet": (0, 1),
            },
        )
        call_river = [
            match
            for match in self._matches("R-H2C", "call_to_river_bet")
            if match.succeeded
        ][0]
        self.assertEqual(call_river.action_index, 13)
        self.assertEqual(
            dict(call_river.dimensions),
            {"position": "BB", "in_position": "OOP", "pot_type": "single-raised",
             "sizing": "small"},
        )

    def test_R05_river_raise_R_H2R(self):
        self._assert_totals(
            "R-H2R",
            {
                "river_triple_barrel": (1, 1),
                "fold_to_river_bet": (0, 1),
                "call_to_river_bet": (0, 1),
                "raise_to_river_bet": (1, 1),
            },
        )
        raise_river = [
            match
            for match in self._matches("R-H2R", "raise_to_river_bet")
            if match.succeeded
        ][0]
        self.assertEqual(raise_river.action_index, 13)
        self.assertEqual(
            dict(raise_river.dimensions),
            {"position": "BB", "in_position": "OOP", "pot_type": "single-raised",
             "sizing": "small"},  # the FACED bet, not BB's own raise
        )
        # NEGATIVE: BTN's fold faces rc == 2 and matches no river response.
        btn_river_indices = {
            match.action_index
            for match in self._evaluate("R-H2R").matches
            if match.actor == "Btn" and match.street is Street.RIVER
            and match.stat_id
            in ("fold_to_river_bet", "call_to_river_bet", "raise_to_river_bet")
        }
        self.assertEqual(btn_river_indices, set())

    def test_R06_triple_barrel_failed_attempt_R_H3(self):
        self._assert_totals(
            "R-H3",
            {
                "river_triple_barrel": (0, 1),  # BTN's river check
                "fold_to_river_bet": (0, 0),
                "call_to_river_bet": (0, 0),
                "raise_to_river_bet": (0, 0),
                "turn_barrel": (1, 1),
                "call_to_turn_barrel": (1, 1),
                "fold_to_turn_barrel": (0, 1),
                "raise_to_turn_barrel": (0, 1),
                "cbet": (1, 1),
                "call_to_cbet": (1, 1),
                "fold_to_cbet": (0, 1),
                "flop_stab": (1, 1),
                "flop_check_raise": (0, 1),
                "donk_bet": (0, 1),
                "delayed_cbet": (0, 0),
                "turn_probe": (0, 0),
            },
        )


_FREQ_EXPECTED = {
    "F-H1": {"bet_freq": (1, 3), "raise_freq": (0, 3), "call_freq": (0, 3),
             "fold_freq": (1, 3)},
    "F-H2": {"bet_freq": (1, 2), "raise_freq": (0, 2), "call_freq": (0, 2),
             "fold_freq": (1, 2)},
    "F-H2C": {"bet_freq": (1, 2), "raise_freq": (0, 2), "call_freq": (1, 2),
              "fold_freq": (0, 2)},
    "F-H2R": {"bet_freq": (1, 2), "raise_freq": (1, 2), "call_freq": (0, 2),
              "fold_freq": (0, 2)},
    "F-H3": {"bet_freq": (1, 5), "raise_freq": (0, 5), "call_freq": (0, 5),
             "fold_freq": (2, 5)},
    "F-H5": {"bet_freq": (1, 4), "raise_freq": (0, 4), "call_freq": (0, 4),
             "fold_freq": (2, 4)},
    "T-H1": {"bet_freq": (1, 4), "raise_freq": (0, 4), "call_freq": (0, 4),
             "fold_freq": (0, 4)},
    "T-H1N": {"bet_freq": (2, 5), "raise_freq": (0, 5), "call_freq": (1, 5),
              "fold_freq": (0, 5)},
    "T-H2": {"bet_freq": (1, 6), "raise_freq": (0, 6), "call_freq": (0, 6),
             "fold_freq": (2, 6)},
    "T-H2P": {"bet_freq": (1, 4), "raise_freq": (0, 4), "call_freq": (0, 4),
              "fold_freq": (1, 4)},
    "T-H3": {"bet_freq": (2, 6), "raise_freq": (0, 6), "call_freq": (1, 6),
             "fold_freq": (1, 6)},
    "T-H3C": {"bet_freq": (2, 6), "raise_freq": (0, 6), "call_freq": (2, 6),
              "fold_freq": (0, 6)},
    "T-H3R": {"bet_freq": (2, 6), "raise_freq": (1, 6), "call_freq": (1, 6),
              "fold_freq": (0, 6)},
    "T-H3N": {"bet_freq": (2, 9), "raise_freq": (0, 9), "call_freq": (2, 9),
              "fold_freq": (2, 9)},
    "R-H1": {"bet_freq": (3, 8), "raise_freq": (0, 8), "call_freq": (2, 8),
             "fold_freq": (0, 8)},
    "R-H1N": {"bet_freq": (2, 7), "raise_freq": (0, 7), "call_freq": (1, 7),
              "fold_freq": (0, 7)},
    "R-H2": {"bet_freq": (3, 9), "raise_freq": (0, 9), "call_freq": (2, 9),
             "fold_freq": (1, 9)},
    "R-H2C": {"bet_freq": (3, 9), "raise_freq": (0, 9), "call_freq": (3, 9),
              "fold_freq": (0, 9)},
    "R-H2R": {"bet_freq": (3, 10), "raise_freq": (1, 10), "call_freq": (2, 10),
              "fold_freq": (1, 10)},
    "R-H3": {"bet_freq": (2, 8), "raise_freq": (0, 8), "call_freq": (2, 8),
             "fold_freq": (0, 8)},
}


class GoldenFrequencyTests(PostflopCatalogTestBase):
    """Frequency family: every non-D3-excluded postflop decision is an
    opportunity for all four stats; the street dimension distinguishes."""

    def test_FR01_frequency_totals_all_fixtures(self):
        for name, expected in _FREQ_EXPECTED.items():
            with self.subTest(fixture=name):
                self._assert_totals(name, expected)

    def test_FR02_street_dimension_flop_turn_river_R_H3(self):
        streets = sorted(
            match.street.name
            for match in self._matches("R-H3", "bet_freq")
            if match.succeeded
        )
        self.assertEqual(streets, ["FLOP", "TURN"])

    def test_FR03_limped_pot_type_and_sizing_F_H5(self):
        bet = [
            match
            for match in self._matches("F-H5", "bet_freq") if match.succeeded
        ][0]
        self.assertEqual(bet.action_index, 6)  # BB's flop bet
        self.assertEqual(
            dict(bet.dimensions),
            {
                "position": "BB",
                "in_position": "NA",  # frequency stats have no reference
                "pot_type": "limped",
                "sizing": "small",  # 15 into 30
            },
        )
        fold = [
            match
            for match in self._matches("F-H5", "fold_freq") if match.succeeded
        ][0]
        self.assertEqual(
            dict(fold.dimensions)["sizing"], "check"  # amountless fold bucket
        )


class GoldenShowdownTests(PostflopCatalogTestBase):
    """Hand-level showdown family (HAND_LEVEL_ANCHOR; P4)."""

    def test_S01_showdown_anchors_S_H1(self):
        self._assert_totals(
            "S-H1",
            {
                "saw_flop": (2, 3),  # SB folded preflop
                "wtsd": (2, 2),  # BTN and BB reached showdown
                "wwsf": (0, 0),  # fail-closed: no outcome data in replay
                "wsd": (0, 0),
            },
        )
        saw = [m for m in self._matches("S-H1", "saw_flop") if m.succeeded]
        self.assertEqual(
            sorted(m.actor for m in saw), ["Bb", "Btn"]
        )
        anchor_match = [m for m in saw if m.actor == "Btn"][0]
        # HAND_LEVEL_ANCHOR: the hand's LAST non-POST action (BB's river
        # call at index 13, street RIVER) — NOT a decision-point provenance.
        self.assertEqual(anchor_match.action_index, 13)
        self.assertEqual(anchor_match.street, Street.RIVER)
        self.assertFalse(anchor_match.heads_up)  # 3 players dealt in
        self.assertEqual(
            dict(anchor_match.dimensions),
            {
                "position": "BTN",
                "in_position": "NA",  # hand-level: no reference opponent
                "pot_type": "single-raised",
            },
        )
        for match in self._matches("S-H1", "wtsd"):
            self.assertTrue(match.succeeded)
            self.assertEqual(match.action_index, 13)
            self.assertEqual(match.street, Street.RIVER)

    def test_S02_river_fold_ending_excluded_S_H2(self):
        self._assert_totals(
            "S-H2",
            {
                "saw_flop": (2, 3),
                "wtsd": (0, 2),  # folder AND remaining player: NO successes
                "wwsf": (0, 0),
                "wsd": (0, 0),
            },
        )
        for match in self._matches("S-H2", "wtsd"):
            self.assertFalse(match.succeeded)  # no showdown occurred
            self.assertEqual(match.action_index, 13)  # BB's river fold
            self.assertEqual(match.street, Street.RIVER)

    def test_S03_preflop_all_in_runout_counts_S_H3(self):
        self._assert_totals(
            "S-H3",
            {
                "saw_flop": (2, 2),
                "wtsd": (2, 2),  # all-in runout: both went to showdown
                "wwsf": (0, 0),
                "wsd": (0, 0),
                "steal": (1, 1),
                "three_bet": (0, 1),
                "fold_to_three_bet": (0, 1),
                "bb_defense": (1, 1),
                "bet_freq": (0, 0),  # no postflop decisions at all
                "raise_freq": (0, 0),
                "call_freq": (0, 0),
                "fold_freq": (0, 0),
            },
        )
        saw = self._matches("S-H3", "saw_flop")[0]
        # HAND_LEVEL_ANCHOR: BB's all-in call (index 3); the last street
        # with a decision is PREFLOP for a truncated runout (documented).
        self.assertEqual(saw.action_index, 3)
        self.assertEqual(saw.street, Street.PREFLOP)
        self.assertTrue(saw.heads_up)  # 2 players dealt in
        self.assertEqual(saw.dimensions["pot_type"], "single-raised")

    def test_S04_preflop_fold_S_H4(self):
        self._assert_totals(
            "S-H4",
            {
                "saw_flop": (1, 2),  # the FOLDER carries a failed opportunity
                "wtsd": (0, 1),  # BB saw no showdown (single never-folded)
                "wwsf": (0, 0),
                "wsd": (0, 0),
                "steal": (0, 1),  # BTN's fold is a failed steal attempt
            },
        )
        saw = self._matches("S-H4", "saw_flop")
        by_actor = {match.actor: match for match in saw}
        self.assertFalse(by_actor["Btn"].succeeded)  # folder: no saw_flop
        self.assertTrue(by_actor["Bb"].succeeded)
        for match in saw:
            self.assertEqual(match.action_index, 2)  # the BTN fold
            self.assertEqual(match.street, Street.PREFLOP)
            self.assertTrue(match.heads_up)

    def test_S05_wwsf_wsd_fail_closed_everywhere(self):
        for name in FIXTURES:
            with self.subTest(fixture=name):
                counts = self._counts(name)
                for stat_id in ("wwsf", "wsd"):
                    self.assertEqual(
                        counts[stat_id],
                        self.opportunity.StatCount(stat_id, 0, 0),
                        "%s/%s" % (name, stat_id),
                    )
                rates = self._evaluate(name).rates()
                for stat_id in ("wwsf", "wsd"):
                    self.assertIsNone(rates[stat_id].raw_rate)
                    self.assertEqual(rates[stat_id].opportunities, 0)

    def test_S06_future_won_rules_in_descriptions(self):
        mapping = self.catalog.postflop_definitions_to_dict()
        for stat_id in ("wwsf", "wsd"):
            description = mapping[stat_id]["description"]
            self.assertIn("outcome_available", description)
            self.assertIn("version bump", description.lower(), stat_id)


class ContinuityTests(PostflopCatalogTestBase):
    """The six pinned stats stay byte-identical to the frozen evaluator."""

    def test_C01_pinned_pairs_match_frozen_evaluator_all_fixtures(self):
        for name in FIXTURES:
            with self.subTest(fixture=name):
                table, button_seat, actions = self._replay_verified(name)
                frozen = self.opportunity.evaluate_hand(
                    table, table.blinds, actions, button_seat=button_seat
                )
                combined = self.catalog.evaluate_postflop_hand(
                    table, table.blinds, actions, button_seat=button_seat
                )
                counts = combined.count_by_stat()
                for stat_id, count in frozen.count_by_stat().items():
                    self.assertEqual(counts[stat_id], count, "%s/%s" % (name, stat_id))

    def test_C02_combined_match_order_pinned_first(self):
        evaluation = self._evaluate("F-H1")
        stat_ids = [match.stat_id for match in evaluation.matches]
        first_catalog = min(
            index
            for index, stat_id in enumerate(stat_ids)
            if stat_id in _POSTFLOP_IDS
        )
        self.assertEqual(
            [stat_id for stat_id in stat_ids[:first_catalog] if stat_id in _PINNED_IDS],
            [stat_id for stat_id in stat_ids[:first_catalog]],
        )


class SkeletonAndRegistryTests(PostflopCatalogTestBase):
    """K-pin analogs: lazy-import RED design + the 49-id combined registry."""

    def test_K01_skeleton_imports_resolve(self):
        self.assertIsNotNone(self.catalog)
        # SURFACE PIN (task.files): the catalog ships as a NAMESPACE package —
        # poker.stats.catalog has NO __init__.py; preflop.py and postflop.py
        # are siblings. Documented deviation from a package-layout stub.
        self.assertIsNone(
            importlib.util.find_spec("poker.stats.catalog").origin,
            "poker.stats.catalog must be a namespace package (no __init__.py)",
        )
        for name in (
            "POSTFLOP_DEFINITIONS_VERSION",
            "POSTFLOP_PREDICATE_VOCABULARY",
            "POSTFLOP_DIMENSION_VOCABULARY",
            "AggressionFactor",
            "PostflopEvaluation",
            "StatRate",
            "list_postflop_definitions",
            "get_postflop_definition",
            "postflop_definitions_to_dict",
            "evaluate_postflop_hand",
            "postflop_counts",
            "postflop_stat_rates",
            "aggression_factors",
        ):
            self.assertTrue(hasattr(self.catalog, name), name)

    def test_K02_no_module_level_catalog_imports(self):
        with open(os.path.abspath(__file__), encoding="utf-8") as handle:
            source = handle.read()
        for lineno, line in enumerate(source.splitlines(), 1):
            if re.match(r"^(import|from)\s+poker\.stats\b", line):
                self.fail(
                    "module-level poker.stats import at line %d: %s" % (lineno, line)
                )

    def test_K03_namespace_package_loads_postflop(self):
        module = importlib.import_module("poker.stats.catalog.postflop")
        self.assertIs(self.catalog, module)
        self.assertEqual(module.__name__, "poker.stats.catalog.postflop")

    def test_R01_registry_is_49_ids_fixed_order_no_collisions(self):
        definitions = self.catalog.list_postflop_definitions()
        ids = tuple(definition.stat_id for definition in definitions)
        self.assertEqual(len(ids), 49)
        self.assertEqual(len(set(ids)), 49, "duplicate stat ids")
        self.assertEqual(ids, _ALL_IDS)
        # The first 6 entries ARE the frozen definitions.py registry objects
        # and the next 17 ARE the preflop catalog objects (same identity —
        # cbet/fold_to_cbet and the preflop 17 are never re-declared).
        frozen = self.definitions.list_definitions()
        preflop_defs = self.preflop.list_preflop_definitions()
        for definition, frozen_def in zip(definitions, frozen):
            self.assertIs(definition, frozen_def)
        for definition, preflop_def in zip(definitions[:23], preflop_defs):
            self.assertIs(definition, preflop_def)
        # The 26 new postflop definitions carry the independent version.
        for definition in definitions[23:]:
            self.assertEqual(
                definition.definition_version,
                self.catalog.POSTFLOP_DEFINITIONS_VERSION,
                definition.stat_id,
            )
        self.assertEqual(self.catalog.POSTFLOP_DEFINITIONS_VERSION, "1.0.0")
        self.assertEqual(self.definitions.DEFINITIONS_VERSION, "1.0.0")
        self.assertEqual(self.preflop.PREFLOP_DEFINITIONS_VERSION, "1.0.0")

    def test_R02_every_definition_exposes_definition_version(self):
        for definition in self.catalog.list_postflop_definitions():
            self.assertIs(type(definition.definition_version), str)
            self.assertTrue(definition.definition_version)

    def test_R03_definitions_to_dict_machine_readable(self):
        mapping = self.catalog.postflop_definitions_to_dict()
        self.assertEqual(set(mapping), set(_ALL_IDS))
        for stat_id, payload in mapping.items():
            self.assertEqual(payload["stat_id"], stat_id)
            self.assertIs(type(payload["definition_version"]), str)
            self.assertTrue(payload["description"])
            self.assertTrue(payload["predicate_spec"], stat_id)
            self.assertTrue(payload["success_spec"], stat_id)
            self.assertTrue(payload["dimensions"], stat_id)
            self.assertIn("D3", payload["exclusions"], stat_id)
        expected_streets = {}
        for stat_id in _POSTFLOP_IDS[:8]:
            expected_streets[stat_id] = ["FLOP"]
        for stat_id in _POSTFLOP_IDS[8:14]:
            expected_streets[stat_id] = ["TURN"]
        for stat_id in _POSTFLOP_IDS[14:18]:
            expected_streets[stat_id] = ["RIVER"]
        for stat_id in _POSTFLOP_IDS[18:22]:
            expected_streets[stat_id] = ["FLOP", "RIVER", "TURN"]
        for stat_id in _POSTFLOP_IDS[22:26]:
            expected_streets[stat_id] = [
                "FLOP",
                "PREFLOP",
                "RIVER",
                "TURN",
            ]  # hand-level anchor streets (sorted names)
        for stat_id, streets in expected_streets.items():
            self.assertEqual(mapping[stat_id]["streets"], streets, stat_id)

    def test_R04_predicate_vocabulary_is_closed(self):
        self.assertEqual(
            self.catalog.POSTFLOP_PREDICATE_VOCABULARY,
            _POSTFLOP_PREDICATE_VOCABULARY,
        )
        used = set()
        for payload in self.catalog.postflop_definitions_to_dict().values():
            keys = set(payload["predicate_spec"])
            self.assertTrue(
                keys <= _POSTFLOP_PREDICATE_VOCABULARY,
                "%s: unknown predicate keys %s" % (payload["stat_id"], keys),
            )
            used.update(keys)
        self.assertEqual(used, _POSTFLOP_PREDICATE_VOCABULARY)

    def test_R05_dimension_vocabulary_is_closed(self):
        self.assertEqual(
            self.catalog.POSTFLOP_DIMENSION_VOCABULARY,
            _POSTFLOP_DIMENSION_VOCABULARY,
        )
        used = set()
        for payload in self.catalog.postflop_definitions_to_dict().values():
            dims = set(payload["dimensions"])
            self.assertTrue(
                dims <= _POSTFLOP_DIMENSION_VOCABULARY,
                "%s: unknown dimension keys %s" % (payload["stat_id"], dims),
            )
            used.update(dims)
        self.assertEqual(used, _POSTFLOP_DIMENSION_VOCABULARY)

    def test_R06_success_actions_within_closed_vocabulary(self):
        for stat_id, payload in self.catalog.postflop_definitions_to_dict().items():
            if stat_id in _HAND_LEVEL_IDS:
                # hand-level measures carry no decided action
                self.assertNotIn("decided_action", payload["success_spec"], stat_id)
                continue
            decided = payload["success_spec"]["decided_action"]
            actions = decided if isinstance(decided, list) else [decided]
            self.assertTrue(
                set(actions) <= _SUCCESS_ACTION_VOCABULARY,
                "%s: %s" % (payload["stat_id"], actions),
            )

    def test_R07_get_definition_unknown_id_fails_closed(self):
        with self.assertRaises(ValueError):
            self.catalog.get_postflop_definition("no_such_stat")

    def test_R08_definitions_are_frozen(self):
        definition = self.catalog.get_postflop_definition("donk_bet")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            definition.stat_id = "mutated"

    def test_R09_new_definition_dimensions_pins(self):
        by_id = {
            definition.stat_id: definition
            for definition in self.catalog.list_postflop_definitions()
        }
        # Decision-point postflop stats: position + in_position + pot_type
        # (+ sizing except the hand-level showdown family).
        for stat_id in _POSTFLOP_IDS[:22]:
            self.assertEqual(
                by_id[stat_id].dimensions,
                ("position", "in_position", "pot_type", "sizing"),
                stat_id,
            )
        for stat_id in _POSTFLOP_IDS[22:]:
            self.assertEqual(
                by_id[stat_id].dimensions,
                ("position", "in_position", "pot_type"),
                stat_id,
            )

    def test_R10_wwsf_wsd_outcome_gate_in_predicate(self):
        mapping = self.catalog.postflop_definitions_to_dict()
        for stat_id in ("wwsf", "wsd"):
            self.assertIs(
                mapping[stat_id]["predicate_spec"]["outcome_available"], True,
                stat_id,
            )


class StatRateContractTests(PostflopCatalogTestBase):
    """Frozen StatRate view + zero-filled counts over the 49-id registry."""

    def test_ZR01_stat_rate_frozen_and_fields(self):
        rate = self.catalog.StatRate("donk_bet", "1.0.0", 2, 3, 2 / 3)
        self.assertEqual(rate.stat_id, "donk_bet")
        self.assertEqual(rate.definition_version, "1.0.0")
        self.assertEqual(rate.successes, 2)
        self.assertEqual(rate.opportunities, 3)
        self.assertEqual(rate.raw_rate, 2 / 3)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            rate.raw_rate = 1.0

    def test_ZR02_stat_rates_zero_fill_and_version(self):
        rates = self.catalog.postflop_stat_rates(self.catalog.postflop_counts([]))
        self.assertEqual(set(rates), set(_ALL_IDS))
        for stat_id, rate in rates.items():
            self.assertEqual(rate.stat_id, stat_id)
            self.assertEqual(
                rate.definition_version,
                self.catalog.get_postflop_definition(stat_id).definition_version,
            )
            self.assertEqual(rate.successes, 0)
            self.assertEqual(rate.opportunities, 0)
            self.assertIsNone(rate.raw_rate)  # never 0.0 on 0 opportunities

    def test_ZR03_counts_unknown_id_fails_closed(self):
        stray = self.opportunity.OpportunityMatch(
            stat_id="no_such_stat",
            actor="X",
            street=Street.FLOP,
            action_index=0,
            succeeded=True,
            heads_up=False,
            dimensions={},
        )
        with self.assertRaises(ValueError):
            self.catalog.postflop_counts([stray])

    def test_ZR04_stat_rates_missing_count_fails_closed(self):
        counts = self.catalog.postflop_counts([])
        del counts["donk_bet"]
        with self.assertRaises(ValueError):
            self.catalog.postflop_stat_rates(counts)


class D5GranularityTests(PostflopCatalogTestBase):
    """D5: one decision point, several stats; never two of the same stat."""

    def test_D01_no_duplicate_stat_id_per_decision_point(self):
        for name in FIXTURES:
            with self.subTest(fixture=name):
                seen = set()
                for match in self._evaluate(name).matches:
                    key = (match.action_index, match.stat_id, match.actor)
                    self.assertNotIn(key, seen, "%s/%s" % (name, key))
                    seen.add(key)

    def test_D02_decision_points_never_repeat_a_stat(self):
        for name in FIXTURES:
            with self.subTest(fixture=name):
                seen = set()
                for match in self._evaluate(name).matches:
                    if match.stat_id in _HAND_LEVEL_IDS:
                        continue  # hand-level anchors are per PLAYER
                    key = (match.action_index, match.stat_id)
                    self.assertNotIn(key, seen, "%s/%s" % (name, key))
                    seen.add(key)


class GoldenAggressionTests(PostflopCatalogTestBase):
    """AF = (postflop bets + raises) / calls — a NON-StatRate measure (P8).

    ``calls == 0`` -> ``af is None`` (divide-by-zero fail-closed even when
    aggression > 0); no postflop actions at all -> ``af is None``
    (no-sample). Pure per-player tallies over FLOP+TURN+RIVER, seat order.
    """

    def _factors(self, name):
        table, button_seat, actions = self._replay_verified(name)
        return self.catalog.aggression_factors(
            table, table.blinds, actions, button_seat=button_seat
        )

    def test_AF01_exact_ratio_A_H1(self):
        factors = self._factors("A-H1")
        self.assertEqual([f.player for f in factors], ["Btn", "Sb", "Bb"])
        btn, sb, bb = factors
        self.assertEqual((btn.bets, btn.raises, btn.calls), (1, 0, 1))
        self.assertEqual(btn.af, 1.0)  # (1 + 0) / 1
        self.assertEqual(btn.aggression, 1)
        self.assertEqual((sb.bets, sb.raises, sb.calls), (0, 0, 0))
        self.assertIsNone(sb.af)  # no postflop actions: no-sample
        self.assertEqual((bb.bets, bb.raises, bb.calls), (1, 0, 1))
        self.assertEqual(bb.af, 1.0)
        # The evaluation carries the SAME frozen tallies.
        evaluation = self._evaluate("A-H1")
        self.assertEqual(evaluation.aggression_factors, factors)

    def test_AF02_calls_zero_fail_closed_F_H1(self):
        factors = self._factors("F-H1")
        by_player = {f.player: f for f in factors}
        # BTN: 1 flop bet, 0 calls -> af None even with aggression > 0.
        self.assertEqual(by_player["Btn"].bets, 1)
        self.assertEqual(by_player["Btn"].calls, 0)
        self.assertIsNone(by_player["Btn"].af)
        # BB: only a check and a fold -> no tallies at all.
        self.assertIsNone(by_player["Bb"].af)
        self.assertIsNone(by_player["Sb"].af)

    def test_AF03_no_postflop_actions_S_H3(self):
        factors = self._factors("S-H3")
        self.assertEqual([f.player for f in factors], ["Btn", "Bb"])
        for factor in factors:
            self.assertEqual((factor.bets, factor.raises, factor.calls), (0, 0, 0))
            self.assertIsNone(factor.af)

    def test_AF04_frozen_and_deterministic(self):
        first = self._factors("A-H1")
        second = self._factors("A-H1")
        self.assertEqual(first, second)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            first[0].bets = 99

    def test_AF05_evaluation_includes_tallies_every_fixture(self):
        for name in FIXTURES:
            with self.subTest(fixture=name):
                evaluation = self._evaluate(name)
                factors = self._factors(name)
                self.assertEqual(evaluation.aggression_factors, factors)


class DeterminismPurityTests(PostflopCatalogTestBase):
    """Byte-identical re-runs, purity, frozen results."""

    @staticmethod
    def _render(evaluation):
        return json.dumps(
            [
                [
                    match.stat_id,
                    match.actor,
                    match.street.name,
                    match.action_index,
                    match.succeeded,
                    match.heads_up,
                    dict(sorted(match.dimensions.items())),
                ]
                for match in evaluation.matches
            ],
            sort_keys=True,
        )

    def test_Z04_determinism_byte_identical_rerun(self):
        first = self._evaluate("A-H1")
        second = self._evaluate("A-H1")
        self.assertEqual(self._render(first), self._render(second))
        self.assertEqual(first.matches, second.matches)
        self.assertEqual(first.count_by_stat(), second.count_by_stat())
        self.assertEqual(first.rates(), second.rates())

    def test_Z05_purity_no_sqlalchemy_no_io(self):
        origin = importlib.util.find_spec(self.catalog.__name__).origin
        self.assertIsNotNone(origin)
        with open(origin, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("sqlalchemy", source)
        self.assertNotIn("open(", source)
        self.assertNotIn("Path(", source)

    def test_Z06_frozen_result_dataclasses(self):
        evaluation = self._evaluate("F-H2")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            evaluation.matches = ()
        rates = evaluation.rates()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            rates["donk_bet"].successes = 99


class BoundaryTests(PostflopCatalogTestBase):
    """Fail-closed boundaries on the composed API."""

    def test_B01X_button_seat_unknown_raises(self):
        table, _button, actions = FIXTURES["F-H1"]
        with self.assertRaises(ValueError):
            self.catalog.evaluate_postflop_hand(
                table, table.blinds, actions, button_seat=99
            )

    def test_B02X_non_table_raises_type_error(self):
        table, button_seat, actions = FIXTURES["F-H1"]
        with self.assertRaises(TypeError):
            self.catalog.evaluate_postflop_hand(
                "not-a-table", table.blinds, actions, button_seat=button_seat
            )

    def test_B03X_non_blinds_raises_type_error(self):
        table, button_seat, actions = FIXTURES["F-H1"]
        with self.assertRaises(TypeError):
            self.catalog.evaluate_postflop_hand(
                table, "not-blinds", actions, button_seat=button_seat
            )

    def test_B04X_non_action_element_fails_closed(self):
        table, button_seat, actions = FIXTURES["F-H1"]
        with self.assertRaises(TypeError):
            self.catalog.evaluate_postflop_hand(
                table,
                table.blinds,
                list(actions) + ["not-an-action"],
                button_seat=button_seat,
            )

    def test_B05X_aggression_factors_type_boundaries(self):
        table, button_seat, actions = FIXTURES["A-H1"]
        with self.assertRaises(TypeError):
            self.catalog.aggression_factors(
                "not-a-table", table.blinds, actions, button_seat=button_seat
            )
        with self.assertRaises(TypeError):
            self.catalog.aggression_factors(
                table, table.blinds, ["not-an-action"], button_seat=button_seat
            )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
