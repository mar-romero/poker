"""Versioned postflop statistic catalog over ``StateEngine.replay`` artifacts.

Task POKER-STATS-POSTFLOP-001 (risk R2, important_calculation; planner PIN
SHEET P1-P9). This module owns the CLOSED registry of the 49 combined stat
definitions — the 6 pinned definitions reused IDENTICALLY from
:mod:`poker.stats.definitions` (never re-declared), the 17 preflop catalog
definitions reused IDENTICALLY from :mod:`poker.stats.catalog.preflop`
(never re-declared) plus 26 NEW postflop definitions under an independent
version constant ``POSTFLOP_DEFINITIONS_VERSION = '1.0.0'`` — and the pure
evaluation that composes them. Sibling of ``preflop.py`` inside the
``poker.stats.catalog`` NAMESPACE package (no ``__init__.py``).

Machine-readable contract: every definition carries ``predicate_spec`` /
``success_spec`` / ``dimensions`` / ``exclusions`` via
``postflop_definitions_to_dict()``; the postflop predicate vocabulary is
CLOSED (``POSTFLOP_PREDICATE_VOCABULARY`` = the preflop keys PLUS exactly
``actor_checked_this_street``, ``flop_ended_checked_through``,
``actor_is_last_street_aggressor``, ``dealt_in``, ``never_folded``,
``hand_level``, ``outcome_available``) and pinned by tests. The dimension
vocabulary (``POSTFLOP_DIMENSION_VOCABULARY``) is
``{position, opener_position, in_position, pot_type, sizing}``; ``heads_up``
stays the dedicated ``OpportunityMatch`` field.

Pinned predicate semantics (PIN SHEET P3; notation as in
``poker.stats.definitions``: raise/call counts are same-street counts
strictly before the decision; a postflop BET counts as the street's first
raise-level action):

* flop ``donk_bet``: flop BET with flop rc == 0 by a player who is NOT the
  preflop final aggressor; the aggressor must exist and still be active.
* flop ``fold_to_donk`` / ``call_to_donk`` / ``raise_to_donk``: flop rc == 1,
  the street bettor exists and is NOT the preflop final aggressor, and the
  actor IS the preflop final aggressor; success FOLD/CALL/RAISE.
* ``flop_stab``: flop BET with rc == 0, cc == 0 and at least one prior
  same-street flop action, ALL of which are CHECKs (checked to); the first
  flop action of the street is never a stab opportunity.
* ``flop_check_raise``: flop rc == 1, the actor CHECKed earlier this street
  and is not the street bettor; success RAISE.
* ``call_to_cbet`` / ``raise_to_cbet``: flop rc == 1, the street bettor IS
  the preflop final aggressor and the actor is not the bettor; success
  CALL/RAISE (the frozen ``fold_to_cbet`` remains the FOLD twin).
* turn ``delayed_cbet``: turn BET with turn rc == 0 after the flop ended
  checked through (no BET/RAISE anywhere on the flop prefix) by the preflop
  final aggressor.
* turn ``turn_probe``: same line but the actor is NOT the preflop final
  aggressor (the aggressor must exist; a limped pot has no probe).
* turn ``turn_barrel``: turn BET with turn rc == 0 by the flop's last
  aggressor (``same_street_last_aggressor`` over the FULL prefix with
  ``Street.FLOP``).
* turn ``fold_to_turn_barrel`` / ``call_to_turn_barrel`` /
  ``raise_to_turn_barrel``: turn rc == 1, the turn street bettor IS the
  flop's last aggressor and the actor is not the bettor; success
  FOLD/CALL/RAISE (bets by non-flop-aggressors match nothing).
* river ``river_triple_barrel``: river BET with river rc == 0 by the player
  who was the last aggressor on BOTH the flop and the turn.
* river ``fold_to_river_bet`` / ``call_to_river_bet`` /
  ``raise_to_river_bet``: river rc == 1 and the actor is not the street
  bettor (unkeyed to the earlier-street line); success FOLD/CALL/RAISE.
* ``bet_freq`` / ``raise_freq`` / ``call_freq`` / ``fold_freq``: EVERY
  non-D3-excluded postflop decision is an opportunity; success = the
  decided action kind is BET/RAISE/CALL/FOLD (``street`` dimension).
* showdown family (P4, HAND-LEVEL): ``saw_flop`` = dealt in AND no FOLD on
  Street.PREFLOP; ``wtsd`` = saw flop AND never FOLDed in the whole hand AND
  at hand end >= 2 players never folded (river-fold-ending hands excluded);
  ``wwsf`` = saw flop AND outcome_available; ``wsd`` = went-to-showdown
  eligibility AND outcome_available. ``outcome_available`` is ALWAYS False
  in pure replay (no winners/showdown participants/amount-won anywhere;
  the HAND_HISTORY_CONTRACT forbids synthesis), so ``wwsf``/``wsd`` emit
  ZERO matches — fail-closed no-sample. Wiring outcome data later requires
  a new data contract and a ``POSTFLOP_DEFINITIONS_VERSION`` bump.

Dimensions (PIN SHEET P5-P7): every postflop match carries ``position``,
``in_position`` ('IP'/'OOP'/'NA'), ``pot_type`` (frozen ``build_pot_type``
over the hand's preflop voluntary kinds; the '3bet+' value is the
AGGREGATION LABEL covering 4bet+ pots) and, for decision-point stats,
``sizing`` (frozen ``build_sizing_bucket`` exactly per the
``poker.features.materialize`` precedent: ``pot_before = int(snapshot.pot)``;
street-scoped ``in_front`` from ``normalize_contributions``; delta via
``poker.engine.rules.amount_delta``; ``remaining`` from the snapshot's
``effective_stack``; response stats carry the FACED street bet's bucket;
FOLD/CHECK share the amountless 'check' bucket).

IP/OOP rule (P5): the postflop acting order is the seated clockwise order
from the button EXCLUDING the button, button LAST (from
``build_positions``' clockwise list: ``clockwise[1:] + [clockwise[0]]``).
The actor is in position versus a unique reference opponent iff its index
in that order is greater. Heads-up degenerate: order ``[BB, BTN]`` so the
BTN(=SB) is IP postflop and BB is OOP. Preflop IP/OOP stays deferred as
recorded. Reference opponents: response stats -> the street bettor;
``donk_bet`` / ``delayed_cbet`` / ``turn_probe`` -> the preflop final
aggressor; ``turn_barrel`` -> the flop's last aggressor;
``river_triple_barrel`` -> the flop+turn aggressor; none for
``flop_stab``, the frequency family and the hand-level showdown family
(value 'NA'). When the pinned reference identity IS the actor himself
(``delayed_cbet``, ``turn_barrel``, ``river_triple_barrel`` re-aggression)
there is no DISTINCT reference opponent and ``in_position`` is 'NA'
(recorded not silent).

Composition (P9): ``evaluate_postflop_hand`` performs a two-replay
composition — replay #1 via the frozen ``poker.stats.evaluate_hand`` (the
pinned six, listed FIRST in the combined ``matches``) and replay #2 for the
postflop catalog; hand-level showdown matches are appended after the
decision-point matches. The composition is PURE: no ORM/database imports,
no IO, no wall-clock, no randomness; evaluation is a deterministic function
of its explicit inputs and composes ONLY public pure helpers. Frozen files
are consumed, never modified. ``aggression_factors`` (P8) exposes the
NON-StatRate AF measure (``(bets + raises) / calls``; ``calls == 0`` ->
``af = None``, divide-by-zero fail-closed even when aggression > 0).
"""

from __future__ import annotations

import dataclasses

from poker.domain.game import (
    Action,
    ActionKind,
    BlindAnteConfig,
    Street,
    TableMetadata,
)
from poker.domain.money import Chips
from poker.domain.pots import normalize_contributions
from poker.engine.rules import amount_delta
from poker.engine.state import StateEngine
from poker.features.schema import (
    build_pot_type,
    build_positions,
    build_sizing_bucket,
)
from poker.stats.definitions import StatDefinition
from poker.stats.catalog.preflop import (
    PREFLOP_PREDICATE_VOCABULARY,
    StatRate,
    list_preflop_definitions,
)
from poker.stats.opportunity import (
    OpportunityMatch,
    StatCount,
    decided_action,
    evaluate_hand,
    is_decision_opportunity,
    is_heads_up,
    same_street_counts,
    same_street_last_aggressor,
)

__all__ = [
    "POSTFLOP_DEFINITIONS_VERSION",
    "POSTFLOP_PREDICATE_VOCABULARY",
    "POSTFLOP_DIMENSION_VOCABULARY",
    "AggressionFactor",
    "PostflopEvaluation",
    "StatRate",
    "aggression_factors",
    "evaluate_postflop_hand",
    "get_postflop_definition",
    "list_postflop_definitions",
    "postflop_counts",
    "postflop_definitions_to_dict",
    "postflop_stat_rates",
]

POSTFLOP_DEFINITIONS_VERSION = "1.0.0"
"""Definition-set version for the NEW postflop definitions (independent
constant; the frozen ``DEFINITIONS_VERSION`` and the preflop
``PREFLOP_DEFINITIONS_VERSION`` stay untouched). Bump on any
new-definition semantics change (D6)."""

# D3 exclusion rule, reused verbatim from poker.stats.definitions (frozen).
_EXCLUSIONS_D3 = (
    "D3 all-in/no-decision exclusions: the actor must be present "
    "(actor_to_act not None) and among active_players, must not already be "
    "all-in (effective_stack[actor] > 0), and the legal_actions must contain "
    "at least one kind other than FOLD; facing-all-in {FOLD, CALL} decisions "
    "REMAIN opportunities (fold-vs-shove is a genuine decision); terminal "
    "snapshots (actor None) never produce matches."
)

POSTFLOP_PREDICATE_VOCABULARY = PREFLOP_PREDICATE_VOCABULARY | frozenset(
    {
        "actor_checked_this_street",
        "flop_ended_checked_through",
        "actor_is_last_street_aggressor",
        "dealt_in",
        "never_folded",
        "hand_level",
        "outcome_available",
    }
)

POSTFLOP_DIMENSION_VOCABULARY = frozenset(
    {
        "position",
        "opener_position",
        "heads_up",  # preflop/pinned definitions' dimension tuples; also the
        # dedicated OpportunityMatch field for the postflop matches
        "in_position",
        "pot_type",
        "sizing",
    }
)

_AGGR = frozenset({ActionKind.BET, ActionKind.RAISE})
_POSTFLOP_STREETS = (Street.FLOP, Street.TURN, Street.RIVER)
_ALL_STREETS = (Street.PREFLOP, Street.FLOP, Street.TURN, Street.RIVER)
_IN_POSITION_IP = "IP"
_IN_POSITION_OOP = "OOP"
_IN_POSITION_NA = "NA"


def _new_definition(stat_id, streets, description, predicate_spec, success_spec,
                    dimensions):
    """One frozen new-definition value under the catalog version constant."""
    return StatDefinition(
        stat_id=stat_id,
        definition_version=POSTFLOP_DEFINITIONS_VERSION,
        description=description,
        streets=frozenset(streets),
        predicate_spec=dict(predicate_spec),
        success_spec=dict(success_spec),
        dimensions=dimensions,
        exclusions=_EXCLUSIONS_D3,
    )


_DIMENSIONS_DECISION = ("position", "in_position", "pot_type", "sizing")
_DIMENSIONS_HAND_LEVEL = ("position", "in_position", "pot_type")

# ---------------------------------------------------------------------------
# The 26 new postflop definitions (fixed registry order; PIN SHEET P2)
# ---------------------------------------------------------------------------

_DONK_PREDICATE = {
    "street": "FLOP",
    "same_street_raise_count_before": 0,
    "actor_is_not": "preflop_final_aggressor",
}

_DONK_RESPONSE_PREDICATE = {
    "street": "FLOP",
    "same_street_raise_count_before": 1,
    "street_bettor_is": "not_preflop_final_aggressor",
    "actor_is": "preflop_final_aggressor",
}

_CBET_RESPONSE_PREDICATE = {
    "street": "FLOP",
    "same_street_raise_count_before": 1,
    "street_bettor_is": "preflop_final_aggressor",
    "actor_is_not": "street_bettor",
}

_DELAYED_PREDICATE = {
    "street": "TURN",
    "same_street_raise_count_before": 0,
    "flop_ended_checked_through": True,
}

_BARREL_RESPONSE_PREDICATE = {
    "street": "TURN",
    "same_street_raise_count_before": 1,
    "street_bettor_is": "flop_last_aggressor",
    "actor_is_not": "street_bettor",
}

_RIVER_RESPONSE_PREDICATE = {
    "street": "RIVER",
    "same_street_raise_count_before": 1,
    "actor_is_not": "street_bettor",
}

_FREQ_PREDICATE = {"street": ["FLOP", "TURN", "RIVER"]}

_DONK_BET_DEF = _new_definition(
    "donk_bet",
    (Street.FLOP,),
    (
        "Donk bet: a flop BET into a flop pot with no flop aggression "
        "(flop raise_count == 0) by a player who is NOT the preflop final "
        "aggressor; the preflop final aggressor must exist and still be "
        "active, so a limped pot has no donk opportunities. Success = "
        "decided BET."
    ),
    _DONK_PREDICATE,
    {"decided_action": "BET"},
    _DIMENSIONS_DECISION,
)

_FOLD_TO_DONK_DEF = _new_definition(
    "fold_to_donk",
    (Street.FLOP,),
    (
        "Fold to donk: the preflop final aggressor FOLDing facing a flop bet "
        "that he did not make himself (flop raise_count == 1; the flop "
        "street bettor exists and is NOT the preflop final aggressor; the "
        "actor IS the preflop final aggressor). Success = decided FOLD."
    ),
    _DONK_RESPONSE_PREDICATE,
    {"decided_action": "FOLD"},
    _DIMENSIONS_DECISION,
)

_CALL_TO_DONK_DEF = _new_definition(
    "call_to_donk",
    (Street.FLOP,),
    (
        "Call to donk: the preflop final aggressor CALLing facing a flop bet "
        "that he did not make himself (same opportunity conditions as "
        "fold_to_donk). Success = decided CALL."
    ),
    _DONK_RESPONSE_PREDICATE,
    {"decided_action": "CALL"},
    _DIMENSIONS_DECISION,
)

_RAISE_TO_DONK_DEF = _new_definition(
    "raise_to_donk",
    (Street.FLOP,),
    (
        "Raise to donk: the preflop final aggressor RAISEing facing a flop "
        "bet that he did not make himself (same opportunity conditions as "
        "fold_to_donk). Success = decided RAISE."
    ),
    _DONK_RESPONSE_PREDICATE,
    {"decided_action": "RAISE"},
    _DIMENSIONS_DECISION,
)

_FLOP_STAB_DEF = _new_definition(
    "flop_stab",
    (Street.FLOP,),
    (
        "Flop stab: a flop BET when checked to — flop raise_count == 0, "
        "call_count == 0, and the flop same-street prefix contains at least "
        "one action with ALL prior flop actions being CHECKs (the first "
        "flop action of the street is never a stab opportunity; the actor "
        "may be the preflop final aggressor — a checked-to c-bet is also a "
        "stab). Success = decided BET."
    ),
    {
        "street": "FLOP",
        "same_street_raise_count_before": 0,
        "same_street_call_count_before": 0,
    },
    {"decided_action": "BET"},
    _DIMENSIONS_DECISION,
)

_FLOP_CHECK_RAISE_DEF = _new_definition(
    "flop_check_raise",
    (Street.FLOP,),
    (
        "Flop check-raise: a flop RAISE facing a flop bet (raise_count == 1) "
        "after the actor CHECKed earlier on the flop "
        "(actor_checked_this_street), with the actor not the street bettor. "
        "A raise without a prior check on this street (e.g. raising a donk "
        "bet) matches nothing. Success = decided RAISE."
    ),
    {
        "street": "FLOP",
        "same_street_raise_count_before": 1,
        "actor_checked_this_street": True,
        "actor_is_not": "street_bettor",
    },
    {"decided_action": "RAISE"},
    _DIMENSIONS_DECISION,
)

_CALL_TO_CBET_DEF = _new_definition(
    "call_to_cbet",
    (Street.FLOP,),
    (
        "Call to continuation bet: a CALL facing a TRUE c-bet — flop "
        "raise_count == 1, that flop bettor IS the preflop final aggressor, "
        "and the actor is not the bettor (the frozen fold_to_cbet remains "
        "the FOLD twin, reused by identity from poker.stats.definitions). "
        "Success = decided CALL."
    ),
    _CBET_RESPONSE_PREDICATE,
    {"decided_action": "CALL"},
    _DIMENSIONS_DECISION,
)

_RAISE_TO_CBET_DEF = _new_definition(
    "raise_to_cbet",
    (Street.FLOP,),
    (
        "Raise to continuation bet: a RAISE facing a TRUE c-bet (same "
        "opportunity conditions as call_to_cbet: flop bettor IS the preflop "
        "final aggressor, actor not the bettor). Success = decided RAISE."
    ),
    _CBET_RESPONSE_PREDICATE,
    {"decided_action": "RAISE"},
    _DIMENSIONS_DECISION,
)

_DELAYED_CBET_DEF = _new_definition(
    "delayed_cbet",
    (Street.TURN,),
    (
        "Delayed continuation bet: a turn BET by the preflop final aggressor "
        "after the flop ended checked through (no BET/RAISE anywhere on the "
        "flop prefix) with no turn aggression yet (turn raise_count == 0). "
        "Success = decided BET."
    ),
    dict(_DELAYED_PREDICATE, actor_is="preflop_final_aggressor"),
    {"decided_action": "BET"},
    _DIMENSIONS_DECISION,
)

_TURN_PROBE_DEF = _new_definition(
    "turn_probe",
    (Street.TURN,),
    (
        "Turn probe: a turn BET (attempt) by a player other than the preflop "
        "final aggressor after the flop ended checked through (no BET/RAISE "
        "anywhere on the flop prefix) with no turn aggression yet; the "
        "preflop final aggressor must exist, so a limped pot has no probe "
        "opportunities. Success = decided BET."
    ),
    dict(_DELAYED_PREDICATE, actor_is_not="preflop_final_aggressor"),
    {"decided_action": "BET"},
    _DIMENSIONS_DECISION,
)

_TURN_BARREL_DEF = _new_definition(
    "turn_barrel",
    (Street.TURN,),
    (
        "Turn barrel: a turn BET (attempt) by the flop's last aggressor "
        "(same_street_last_aggressor over the FULL prefix with "
        "Street.FLOP) with no turn aggression yet (turn raise_count == 0). "
        "Success = decided BET."
    ),
    {
        "street": "TURN",
        "same_street_raise_count_before": 0,
        "actor_is_last_street_aggressor": "FLOP",
    },
    {"decided_action": "BET"},
    _DIMENSIONS_DECISION,
)

_FOLD_TO_TURN_BARREL_DEF = _new_definition(
    "fold_to_turn_barrel",
    (Street.TURN,),
    (
        "Fold to turn barrel: a FOLD facing a turn bet that extends the flop "
        "line — turn raise_count == 1 and the turn street bettor IS the "
        "flop's last aggressor (keyed to the flop line; turn bets by other "
        "players match nothing), actor not the bettor. Success = decided "
        "FOLD."
    ),
    _BARREL_RESPONSE_PREDICATE,
    {"decided_action": "FOLD"},
    _DIMENSIONS_DECISION,
)

_CALL_TO_TURN_BARREL_DEF = _new_definition(
    "call_to_turn_barrel",
    (Street.TURN,),
    (
        "Call to turn barrel: a CALL facing a turn bet that extends the flop "
        "line (same opportunity conditions as fold_to_turn_barrel: the turn "
        "street bettor IS the flop's last aggressor). Success = decided "
        "CALL."
    ),
    _BARREL_RESPONSE_PREDICATE,
    {"decided_action": "CALL"},
    _DIMENSIONS_DECISION,
)

_RAISE_TO_TURN_BARREL_DEF = _new_definition(
    "raise_to_turn_barrel",
    (Street.TURN,),
    (
        "Raise to turn barrel: a RAISE facing a turn bet that extends the "
        "flop line (same opportunity conditions as fold_to_turn_barrel: the "
        "turn street bettor IS the flop's last aggressor). Success = "
        "decided RAISE."
    ),
    _BARREL_RESPONSE_PREDICATE,
    {"decided_action": "RAISE"},
    _DIMENSIONS_DECISION,
)

_RIVER_TRIPLE_BARREL_DEF = _new_definition(
    "river_triple_barrel",
    (Street.RIVER,),
    (
        "Triple barrel: a river BET by the player who was the last aggressor "
        "on BOTH the flop and the turn (same_street_last_aggressor over the "
        "FULL prefix with Street.FLOP and Street.TURN) with no river "
        "aggression yet (river raise_count == 0). A flop aggressor who "
        "missed the turn bet matches nothing. Success = decided BET."
    ),
    {
        "street": "RIVER",
        "same_street_raise_count_before": 0,
        "actor_is_last_street_aggressor": ["FLOP", "TURN"],
    },
    {"decided_action": "BET"},
    _DIMENSIONS_DECISION,
)

_FOLD_TO_RIVER_BET_DEF = _new_definition(
    "fold_to_river_bet",
    (Street.RIVER,),
    (
        "Fold to river bet: a FOLD facing a river bet (river raise_count == "
        "1; the street bettor must exist) by a player who is not the "
        "bettor — deliberately unkeyed to the earlier-street line. Success "
        "= decided FOLD."
    ),
    _RIVER_RESPONSE_PREDICATE,
    {"decided_action": "FOLD"},
    _DIMENSIONS_DECISION,
)

_CALL_TO_RIVER_BET_DEF = _new_definition(
    "call_to_river_bet",
    (Street.RIVER,),
    (
        "Call to river bet: a CALL facing a river bet (same opportunity "
        "conditions as fold_to_river_bet: river raise_count == 1, actor not "
        "the street bettor, unkeyed to the earlier-street line). Success = "
        "decided CALL."
    ),
    _RIVER_RESPONSE_PREDICATE,
    {"decided_action": "CALL"},
    _DIMENSIONS_DECISION,
)

_RAISE_TO_RIVER_BET_DEF = _new_definition(
    "raise_to_river_bet",
    (Street.RIVER,),
    (
        "Raise to river bet: a RAISE facing a river bet (same opportunity "
        "conditions as fold_to_river_bet: river raise_count == 1, actor not "
        "the street bettor, unkeyed to the earlier-street line). Success = "
        "decided RAISE."
    ),
    _RIVER_RESPONSE_PREDICATE,
    {"decided_action": "RAISE"},
    _DIMENSIONS_DECISION,
)

_FREQ_SUCCESS_TEXT = (
    "every non-D3-excluded postflop decision (FLOP/TURN/RIVER) is an "
    "opportunity; success = the decided action kind is"
)

_BET_FREQ_DEF = _new_definition(
    "bet_freq",
    _POSTFLOP_STREETS,
    (
        "Bet frequency: %s BET. The street dimension distinguishes the "
        "streets; checks and folds are failed opportunities." % _FREQ_SUCCESS_TEXT
    ),
    _FREQ_PREDICATE,
    {"decided_action": "BET"},
    _DIMENSIONS_DECISION,
)

_RAISE_FREQ_DEF = _new_definition(
    "raise_freq",
    _POSTFLOP_STREETS,
    "Raise frequency: %s RAISE." % _FREQ_SUCCESS_TEXT,
    _FREQ_PREDICATE,
    {"decided_action": "RAISE"},
    _DIMENSIONS_DECISION,
)

_CALL_FREQ_DEF = _new_definition(
    "call_freq",
    _POSTFLOP_STREETS,
    "Call frequency: %s CALL." % _FREQ_SUCCESS_TEXT,
    _FREQ_PREDICATE,
    {"decided_action": "CALL"},
    _DIMENSIONS_DECISION,
)

_FOLD_FREQ_DEF = _new_definition(
    "fold_freq",
    _POSTFLOP_STREETS,
    "Fold frequency: %s FOLD." % _FREQ_SUCCESS_TEXT,
    _FREQ_PREDICATE,
    {"decided_action": "FOLD"},
    _DIMENSIONS_DECISION,
)

_SAW_FLOP_DEF = _new_definition(
    "saw_flop",
    _ALL_STREETS,
    (
        "Saw flop (HAND-LEVEL measure): one match per dealt-in player "
        "(seated with a name at hand start). Success = the player made no "
        "FOLD on Street.PREFLOP. HAND_LEVEL_ANCHOR: action_index is the "
        "index of the hand's LAST non-POST action and street is that "
        "action's street (the last street with a decision) — distinct from "
        "decision-point provenance. NOTE: whether the flop was actually "
        "dealt is not observable in pure replay (the engine carries no "
        "board data), so the mechanical no-preflop-fold rule is the "
        "fail-closed observable approximation (recorded not silent; e.g. a "
        "preflop all-in runout counts for the non-folder)."
    ),
    {"hand_level": True, "dealt_in": True},
    {"no_fold_on_street": "PREFLOP"},
    _DIMENSIONS_HAND_LEVEL,
)

_WTSD_DEF = _new_definition(
    "wtsd",
    _ALL_STREETS,
    (
        "Went to showdown (HAND-LEVEL measure): opportunity = players who "
        "saw the flop (dealt in with no FOLD on Street.PREFLOP — the same "
        "eligibility as the saw_flop successes). Success = went to "
        "showdown: the player never FOLDed in the whole hand AND at hand "
        "end at least two players never folded. A river-fold-ending hand is "
        "excluded: the folder AND the remaining player both carry failed "
        "opportunities, never successes. All-in runouts count (>= 2 "
        "never-folded players at hand end with no further betting). "
        "HAND_LEVEL_ANCHOR as for saw_flop."
    ),
    {"hand_level": True, "dealt_in": True},
    {"never_folded": True, "showdown_reached": True},
    _DIMENSIONS_HAND_LEVEL,
)

_WWSF_DEF = _new_definition(
    "wwsf",
    _ALL_STREETS,
    (
        "Won when saw flop (HAND-LEVEL measure): opportunity = a saw-flop "
        "player (dealt in, no FOLD on Street.PREFLOP) WITH outcome data "
        "available; success = the player WON money after seeing the flop. "
        "outcome_available is ALWAYS False in pure replay (the engine's "
        "StateResult carries no winners, no showdown participants and no "
        "amount-won; the HAND_HISTORY_CONTRACT forbids synthesis), so this "
        "definition emits ZERO matches — fail-closed no-sample (raw_rate "
        "None, never 0%). Future 'won' inclusion rules (documented for the "
        "wiring task): a saw-flop player counts as won when wired outcome "
        "data records a positive amount won for that player in this hand "
        "(uncalled-return-only wins included; split pots count once per "
        "winning player). Wiring outcome data requires a new data contract "
        "AND a POSTFLOP_DEFINITIONS_VERSION bump."
    ),
    {"hand_level": True, "dealt_in": True, "outcome_available": True},
    {"won": True},
    _DIMENSIONS_HAND_LEVEL,
)

_WSD_DEF = _new_definition(
    "wsd",
    _ALL_STREETS,
    (
        "Won at showdown (HAND-LEVEL measure): opportunity = a "
        "went-to-showdown player (dealt in, never FOLDed in the whole hand, "
        "at hand end at least two players never folded) WITH outcome data "
        "available; success = the player WON money at showdown. "
        "outcome_available is ALWAYS False in pure replay (no winners / "
        "showdown participants / amount-won anywhere; the "
        "HAND_HISTORY_CONTRACT forbids synthesis), so this definition emits "
        "ZERO matches — fail-closed no-sample (raw_rate None, never 0%). "
        "Same future-wiring contract and POSTFLOP_DEFINITIONS_VERSION bump "
        "requirement as wwsf."
    ),
    {"hand_level": True, "never_folded": True, "outcome_available": True},
    {"won": True},
    _DIMENSIONS_HAND_LEVEL,
)

_NEW_DEFINITIONS = (
    _DONK_BET_DEF,
    _FOLD_TO_DONK_DEF,
    _CALL_TO_DONK_DEF,
    _RAISE_TO_DONK_DEF,
    _FLOP_STAB_DEF,
    _FLOP_CHECK_RAISE_DEF,
    _CALL_TO_CBET_DEF,
    _RAISE_TO_CBET_DEF,
    _DELAYED_CBET_DEF,
    _TURN_PROBE_DEF,
    _TURN_BARREL_DEF,
    _FOLD_TO_TURN_BARREL_DEF,
    _CALL_TO_TURN_BARREL_DEF,
    _RAISE_TO_TURN_BARREL_DEF,
    _RIVER_TRIPLE_BARREL_DEF,
    _FOLD_TO_RIVER_BET_DEF,
    _CALL_TO_RIVER_BET_DEF,
    _RAISE_TO_RIVER_BET_DEF,
    _BET_FREQ_DEF,
    _RAISE_FREQ_DEF,
    _CALL_FREQ_DEF,
    _FOLD_FREQ_DEF,
    _SAW_FLOP_DEF,
    _WTSD_DEF,
    _WWSF_DEF,
    _WSD_DEF,
)

_DECISION_STAT_ORDER = tuple(
    definition.stat_id for definition in _NEW_DEFINITIONS[:22]
)
_HAND_LEVEL_STAT_ORDER = tuple(
    definition.stat_id for definition in _NEW_DEFINITIONS[22:]
)


def list_postflop_definitions():
    """All 49 combined definitions in fixed registry order.

    The first 23 entries are the frozen pinned-six + preflop catalog
    definitions returned by ``list_preflop_definitions()`` (same objects,
    same order — cbet/fold_to_cbet and the preflop 17 are reused by
    identity, never re-declared); the remaining 26 are the new postflop
    definitions in the plan's fixed order. Deterministic; no id collisions.
    """
    return tuple(list_preflop_definitions()) + _NEW_DEFINITIONS


_DEFINITIONS_BY_ID = {
    definition.stat_id: definition for definition in list_postflop_definitions()
}


def get_postflop_definition(stat_id):
    """One postflop-catalog definition by stat id; unknown ids fail closed."""
    try:
        return _DEFINITIONS_BY_ID[stat_id]
    except (KeyError, TypeError):
        raise ValueError("unknown statistic id: %r" % (stat_id,)) from None


def postflop_definitions_to_dict():
    """Introspectable {stat_id: payload} registry (machine-readable)."""
    return {
        definition.stat_id: definition.to_dict()
        for definition in list_postflop_definitions()
    }


@dataclasses.dataclass(frozen=True)
class AggressionFactor:
    """NON-StatRate aggression measure for one player (PIN SHEET P8).

    Pure per-player tallies over FLOP+TURN+RIVER from the action sequence;
    ``aggression = bets + raises`` and ``af = aggression / calls`` with the
    divide-by-zero rule FAIL-CLOSED: ``calls == 0`` -> ``af is None`` (even
    when aggression > 0 — a player who only bet/raised has no defined AF
    under the pinned rule), which also covers the no-sample case (no
    postflop actions at all).
    """

    player: str
    bets: int
    raises: int
    calls: int

    @property
    def aggression(self):
        return self.bets + self.raises

    @property
    def af(self):
        if self.calls == 0:
            return None
        return (self.bets + self.raises) / self.calls


@dataclasses.dataclass(frozen=True)
class PostflopEvaluation:
    """All combined matches of one replayed hand (pinned six FIRST) plus
    the NON-StatRate aggression-factor tallies (P8)."""

    matches: tuple
    aggression_factors: tuple

    def count_by_stat(self):
        """{stat_id: StatCount} zero-filled over the full 49-def registry."""
        return postflop_counts(self.matches)

    def rates(self):
        """{stat_id: StatRate} carrying definition_version."""
        return postflop_stat_rates(self.count_by_stat())


# ---------------------------------------------------------------------------
# Pure helpers (PIN SHEET P5-P7)
# ---------------------------------------------------------------------------


def _postflop_acting_order(seat_numbers, button_seat):
    """Seat numbers in postflop acting order (PIN SHEET P5).

    The seated clockwise order from the button EXCLUDING the button, button
    LAST (``build_positions`` clockwise list: ``clockwise[1:] +
    [clockwise[0]]``). Heads-up degenerate: order ``[BB, BTN]`` so the
    BTN(=SB) is IP postflop and BB is OOP.
    """
    seats = sorted(int(seat) for seat in seat_numbers)
    start = seats.index(int(button_seat))
    clockwise = seats[start:] + seats[:start]
    return tuple(clockwise[1:] + clockwise[:1])


def _in_position_value(order_seats, seat_of, actor, reference):
    """'IP'/'OOP' versus a unique reference opponent, else 'NA' (P5).

    The actor is in position iff its seat index in the postflop acting
    order is greater than the reference's. A missing reference (no unique
    reference opponent for the definition) and a reference that IS the
    actor himself (delayed_cbet / turn_barrel / river_triple_barrel
    re-aggression — no DISTINCT opponent) both yield 'NA'.
    """
    if reference is None or reference == actor:
        return _IN_POSITION_NA
    actor_index = order_seats.index(seat_of[actor])
    reference_index = order_seats.index(seat_of[reference])
    return _IN_POSITION_IP if actor_index > reference_index else _IN_POSITION_OOP


def _pot_type_of(actions):
    """Hand-level pot type (P6): frozen build_pot_type over the hand's
    preflop voluntary kinds (all PREFLOP actions excluding POST)."""
    return build_pot_type(
        [
            action.kind
            for action in actions
            if action.street is Street.PREFLOP and action.kind is not ActionKind.POST
        ]
    )


def _hand_anchor(actions):
    """HAND_LEVEL_ANCHOR (P4): (action_index, street) of the hand's LAST
    non-POST action; the street is the last street with a decision."""
    for index in range(len(actions) - 1, -1, -1):
        if actions[index].kind is not ActionKind.POST:
            return index, actions[index].street
    raise ValueError(
        "a replayed hand contains at least the blind POST batch; no "
        "non-POST action found for the hand-level anchor"
    )


def _sizing_own_bucket(point):
    """The actor's own decided-action sizing bucket (materialize precedent).

    ``pot_before = int(snapshot.pot)``; street-scoped ``in_front`` from
    ``normalize_contributions`` over the same-street prefix; delta via
    ``rules.amount_delta``; ``remaining = int(snapshot.effective_stack)``;
    FOLD/CHECK share the amountless 'check' bucket.
    """
    action = point.action
    if action.amount is None:  # FOLD/CHECK: amountless bucket
        return build_sizing_bucket(
            action.kind, 0, point.snapshot.pot, 0, action.street, point.raise_count
        )
    same_street = [step for step in point.prefix if step.street is action.street]
    in_front = normalize_contributions(same_street).get(
        action.actor, Chips(0)
    ).value
    delta = amount_delta(int(action.amount.value), action.amount_semantics, in_front)
    if delta is None:
        raise ValueError(
            "impossible TOTAL_TO history for action %r (own sizing delta)"
            % (action.provenance,)
        )
    return build_sizing_bucket(
        action.kind,
        delta,
        int(point.snapshot.pot),
        int(point.snapshot.effective_stack[action.actor]),
        action.street,
        point.raise_count,
    )


def _sizing_faced_bucket(point):
    """The FACED street bet's sizing bucket (response stats, P7).

    The street bettor's action is located in the prefix and its bucket is
    computed with the bettor's street-scoped in_front and remaining stack
    derived from the same prefix rules (initial stack minus cumulative
    contributions before the bettor's action; pot before the bettor's
    action is the sum of those contributions).
    """
    if point.street_bettor_index is None:
        raise ValueError(
            "response predicate requires a same-street bettor action before "
            "the decision"
        )
    bettor_action = point.prefix[point.street_bettor_index]
    before = list(point.prefix[: point.street_bettor_index])
    contributed = normalize_contributions(before)
    pot_before = sum(chips.value for chips in contributed.values())
    street_actions = [step for step in before if step.street is bettor_action.street]
    in_front = normalize_contributions(street_actions).get(
        bettor_action.actor, Chips(0)
    ).value
    delta = amount_delta(
        int(bettor_action.amount.value), bettor_action.amount_semantics, in_front
    )
    if delta is None:
        raise ValueError(
            "impossible TOTAL_TO history for action %r (faced sizing delta)"
            % (bettor_action.provenance,)
        )
    remaining = point.stack_amount[bettor_action.actor] - contributed.get(
        bettor_action.actor, Chips(0)
    ).value
    street_raise_count = sum(1 for step in street_actions if step.kind in _AGGR)
    return build_sizing_bucket(
        bettor_action.kind,
        delta,
        pot_before,
        remaining,
        bettor_action.street,
        street_raise_count,
    )


# ---------------------------------------------------------------------------
# Pure catalog evaluation (replay #2; public helpers only)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _DecisionPoint:
    """Enrichment of one non-excluded decision point (single pure pass)."""

    snapshot: object
    decided_index: int
    action: object
    actor: str
    position: str
    heads_up: bool
    raise_count: int
    call_count: int
    prefix: tuple
    preflop_aggressor: str | None
    aggressor_active: bool
    street_bettor: str | None
    street_bettor_index: int | None
    checked_this_street: bool
    flop_checked_through: bool
    flop_aggressor: str | None
    turn_aggressor: str | None
    pot_type: str
    order_seats: tuple
    name_to_seat: dict
    stack_amount: dict


def _enrich_point(snapshot, actions, positions, name_to_seat, pot_type,
                  order_seats, stack_amount):
    """Enrich one non-excluded decision point with the line facts the
    postflop predicates need (per-street precomputation in one pure pass)."""
    decided_index, action = decided_action(snapshot, actions)
    actor = snapshot.actor_to_act
    if actor not in name_to_seat:
        raise ValueError("actor %r has no seat on the replayed table" % (actor,))
    prefix = tuple(actions[:decided_index])
    raise_count, call_count = same_street_counts(prefix, snapshot.street)
    preflop_aggressor = same_street_last_aggressor(prefix, Street.PREFLOP)
    street_bettor = None
    street_bettor_index = None
    for index, step in enumerate(prefix):
        if step.street is snapshot.street and step.kind in _AGGR:
            street_bettor = step.actor
            street_bettor_index = index
    checked_this_street = any(
        step.street is snapshot.street
        and step.kind is ActionKind.CHECK
        and step.actor == actor
        for step in prefix
    )
    flop_aggressor = same_street_last_aggressor(prefix, Street.FLOP)
    turn_aggressor = same_street_last_aggressor(prefix, Street.TURN)
    flop_checked_through = snapshot.street is not Street.FLOP and not any(
        step.street is Street.FLOP and step.kind in _AGGR for step in prefix
    )
    return _DecisionPoint(
        snapshot=snapshot,
        decided_index=decided_index,
        action=action,
        actor=actor,
        position=positions[name_to_seat[actor]],
        heads_up=is_heads_up(snapshot),
        raise_count=raise_count,
        call_count=call_count,
        prefix=prefix,
        preflop_aggressor=preflop_aggressor,
        aggressor_active=(
            preflop_aggressor is not None
            and preflop_aggressor in snapshot.active_players
        ),
        street_bettor=street_bettor,
        street_bettor_index=street_bettor_index,
        checked_this_street=checked_this_street,
        flop_checked_through=flop_checked_through,
        flop_aggressor=flop_aggressor,
        turn_aggressor=turn_aggressor,
        pot_type=pot_type,
        order_seats=order_seats,
        name_to_seat=name_to_seat,
        stack_amount=stack_amount,
    )


def _postflop_match(point, stat_id, succeeded, *, reference=None, sizing=None):
    """One OpportunityMatch for a postflop stat (fixed field semantics)."""
    dimensions = {
        "position": point.position,
        "in_position": _in_position_value(
            point.order_seats, point.name_to_seat, point.actor, reference
        ),
        "pot_type": point.pot_type,
    }
    if sizing is not None:
        dimensions["sizing"] = sizing
    return OpportunityMatch(
        stat_id=stat_id,
        actor=point.actor,
        street=point.snapshot.street,
        action_index=point.decided_index,
        succeeded=succeeded,
        heads_up=point.heads_up,
        dimensions=dimensions,
    )


# -- flop matchers ----------------------------------------------------------


def _match_donk_bet(point):
    """P3: flop BET, flop rc == 0, actor is NOT the preflop final aggressor
    (which must exist and be active)."""
    if point.snapshot.street is not Street.FLOP or point.raise_count != 0:
        return None
    if point.preflop_aggressor is None or not point.aggressor_active:
        return None
    if point.actor == point.preflop_aggressor:
        return None
    return _postflop_match(
        point,
        "donk_bet",
        point.action.kind is ActionKind.BET,
        reference=point.preflop_aggressor,
        sizing=_sizing_own_bucket(point),
    )


def _donk_response(point, stat_id, succeeded_kinds):
    """P3: flop rc == 1, street bettor is NOT the preflop final aggressor,
    and the actor IS the preflop final aggressor; success kinds."""
    if point.snapshot.street is not Street.FLOP or point.raise_count != 1:
        return None
    if point.preflop_aggressor is None:
        return None
    if point.street_bettor is None or point.street_bettor == point.preflop_aggressor:
        return None
    if point.actor != point.preflop_aggressor:
        return None
    return _postflop_match(
        point,
        stat_id,
        point.action.kind in succeeded_kinds,
        reference=point.street_bettor,
        sizing=_sizing_faced_bucket(point),
    )


def _match_fold_to_donk(point):
    return _donk_response(point, "fold_to_donk", (ActionKind.FOLD,))


def _match_call_to_donk(point):
    return _donk_response(point, "call_to_donk", (ActionKind.CALL,))


def _match_raise_to_donk(point):
    return _donk_response(point, "raise_to_donk", (ActionKind.RAISE,))


def _match_flop_stab(point):
    """P3: flop BET, rc == 0, cc == 0, checked-to (>= 1 prior flop action
    and ALL prior flop actions are CHECKs)."""
    if point.snapshot.street is not Street.FLOP:
        return None
    if point.raise_count != 0 or point.call_count != 0:
        return None
    prior_flop = [step for step in point.prefix if step.street is Street.FLOP]
    if not prior_flop:
        return None
    if any(step.kind is not ActionKind.CHECK for step in prior_flop):
        return None
    return _postflop_match(
        point,
        "flop_stab",
        point.action.kind is ActionKind.BET,
        sizing=_sizing_own_bucket(point),
    )


def _match_flop_check_raise(point):
    """P3: flop rc == 1, the actor checked this street and is not the
    street bettor; success RAISE."""
    if point.snapshot.street is not Street.FLOP or point.raise_count != 1:
        return None
    if not point.checked_this_street:
        return None
    if point.street_bettor is None or point.actor == point.street_bettor:
        return None
    return _postflop_match(
        point,
        "flop_check_raise",
        point.action.kind is ActionKind.RAISE,
        reference=point.street_bettor,
        sizing=_sizing_own_bucket(point),
    )


def _cbet_response(point, stat_id, succeeded_kinds):
    """P3: flop rc == 1, the street bettor IS the preflop final aggressor
    and the actor is not the bettor (the frozen fold_to_cbet stays the FOLD
    twin)."""
    if point.snapshot.street is not Street.FLOP or point.raise_count != 1:
        return None
    if point.preflop_aggressor is None:
        return None
    if point.street_bettor != point.preflop_aggressor:
        return None
    if point.actor == point.street_bettor:
        return None
    return _postflop_match(
        point,
        stat_id,
        point.action.kind in succeeded_kinds,
        reference=point.street_bettor,
        sizing=_sizing_faced_bucket(point),
    )


def _match_call_to_cbet(point):
    return _cbet_response(point, "call_to_cbet", (ActionKind.CALL,))


def _match_raise_to_cbet(point):
    return _cbet_response(point, "raise_to_cbet", (ActionKind.RAISE,))


# -- turn matchers -----------------------------------------------------------


def _match_delayed_cbet(point):
    """P3: turn BET, turn rc == 0, the flop ended checked through and the
    actor IS the preflop final aggressor."""
    if point.snapshot.street is not Street.TURN or point.raise_count != 0:
        return None
    if not point.flop_checked_through:
        return None
    if point.preflop_aggressor is None or point.actor != point.preflop_aggressor:
        return None
    return _postflop_match(
        point,
        "delayed_cbet",
        point.action.kind is ActionKind.BET,
        sizing=_sizing_own_bucket(point),
    )


def _match_turn_probe(point):
    """P3: turn BET, turn rc == 0, the flop ended checked through and the
    actor is NOT the preflop final aggressor (which must exist)."""
    if point.snapshot.street is not Street.TURN or point.raise_count != 0:
        return None
    if not point.flop_checked_through:
        return None
    if point.preflop_aggressor is None or point.actor == point.preflop_aggressor:
        return None
    return _postflop_match(
        point,
        "turn_probe",
        point.action.kind is ActionKind.BET,
        reference=point.preflop_aggressor,
        sizing=_sizing_own_bucket(point),
    )


def _match_turn_barrel(point):
    """P3: turn BET, turn rc == 0, the actor IS the flop's last aggressor
    (same_street_last_aggressor over the FULL prefix with Street.FLOP)."""
    if point.snapshot.street is not Street.TURN or point.raise_count != 0:
        return None
    if point.flop_aggressor is None or point.actor != point.flop_aggressor:
        return None
    return _postflop_match(
        point,
        "turn_barrel",
        point.action.kind is ActionKind.BET,
        sizing=_sizing_own_bucket(point),
    )


def _barrel_response(point, stat_id, succeeded_kinds):
    """P3: turn rc == 1, the turn street bettor IS the flop's last
    aggressor and the actor is not the bettor; success kinds."""
    if point.snapshot.street is not Street.TURN or point.raise_count != 1:
        return None
    if point.flop_aggressor is None or point.street_bettor != point.flop_aggressor:
        return None
    if point.actor == point.street_bettor:
        return None
    return _postflop_match(
        point,
        stat_id,
        point.action.kind in succeeded_kinds,
        reference=point.street_bettor,
        sizing=_sizing_faced_bucket(point),
    )


def _match_fold_to_turn_barrel(point):
    return _barrel_response(point, "fold_to_turn_barrel", (ActionKind.FOLD,))


def _match_call_to_turn_barrel(point):
    return _barrel_response(point, "call_to_turn_barrel", (ActionKind.CALL,))


def _match_raise_to_turn_barrel(point):
    return _barrel_response(point, "raise_to_turn_barrel", (ActionKind.RAISE,))


# -- river matchers ----------------------------------------------------------


def _match_river_triple_barrel(point):
    """P3: river BET, river rc == 0, the actor IS the last aggressor on BOTH
    the flop and the turn (over the FULL prefix)."""
    if point.snapshot.street is not Street.RIVER or point.raise_count != 0:
        return None
    if point.flop_aggressor is None or point.turn_aggressor is None:
        return None
    if point.actor != point.flop_aggressor or point.actor != point.turn_aggressor:
        return None
    return _postflop_match(
        point,
        "river_triple_barrel",
        point.action.kind is ActionKind.BET,
        sizing=_sizing_own_bucket(point),
    )


def _river_response(point, stat_id, succeeded_kinds):
    """P3: river rc == 1, the actor is not the street bettor (unkeyed to
    the earlier-street line); success kinds."""
    if point.snapshot.street is not Street.RIVER or point.raise_count != 1:
        return None
    if point.street_bettor is None or point.actor == point.street_bettor:
        return None
    return _postflop_match(
        point,
        stat_id,
        point.action.kind in succeeded_kinds,
        reference=point.street_bettor,
        sizing=_sizing_faced_bucket(point),
    )


def _match_fold_to_river_bet(point):
    return _river_response(point, "fold_to_river_bet", (ActionKind.FOLD,))


def _match_call_to_river_bet(point):
    return _river_response(point, "call_to_river_bet", (ActionKind.CALL,))


def _match_raise_to_river_bet(point):
    return _river_response(point, "raise_to_river_bet", (ActionKind.RAISE,))


# -- frequency matchers ------------------------------------------------------


def _frequency_match(point, stat_id, decided_kind):
    """P3: EVERY non-D3-excluded postflop decision is an opportunity."""
    if point.snapshot.street not in _POSTFLOP_STREETS:
        return None
    return _postflop_match(
        point,
        stat_id,
        point.action.kind is decided_kind,
        sizing=_sizing_own_bucket(point),
    )


def _match_bet_freq(point):
    return _frequency_match(point, "bet_freq", ActionKind.BET)


def _match_raise_freq(point):
    return _frequency_match(point, "raise_freq", ActionKind.RAISE)


def _match_call_freq(point):
    return _frequency_match(point, "call_freq", ActionKind.CALL)


def _match_fold_freq(point):
    return _frequency_match(point, "fold_freq", ActionKind.FOLD)


_MATCHERS = {
    "donk_bet": _match_donk_bet,
    "fold_to_donk": _match_fold_to_donk,
    "call_to_donk": _match_call_to_donk,
    "raise_to_donk": _match_raise_to_donk,
    "flop_stab": _match_flop_stab,
    "flop_check_raise": _match_flop_check_raise,
    "call_to_cbet": _match_call_to_cbet,
    "raise_to_cbet": _match_raise_to_cbet,
    "delayed_cbet": _match_delayed_cbet,
    "turn_probe": _match_turn_probe,
    "turn_barrel": _match_turn_barrel,
    "fold_to_turn_barrel": _match_fold_to_turn_barrel,
    "call_to_turn_barrel": _match_call_to_turn_barrel,
    "raise_to_turn_barrel": _match_raise_to_turn_barrel,
    "river_triple_barrel": _match_river_triple_barrel,
    "fold_to_river_bet": _match_fold_to_river_bet,
    "call_to_river_bet": _match_call_to_river_bet,
    "raise_to_river_bet": _match_raise_to_river_bet,
    "bet_freq": _match_bet_freq,
    "raise_freq": _match_raise_freq,
    "call_freq": _match_call_freq,
    "fold_freq": _match_fold_freq,
    # the hand-level showdown family lands with the showdown batch
    # (staged implementation; the registry definitions already exist).
}


def _hand_level_matches(table, actions, positions, seat_of, pot_type,
                        order_seats):
    """HAND-LEVEL showdown family (PIN SHEET P4).

    One OpportunityMatch per eligible player, players iterated in ascending
    seat order, stats in fixed registry order (saw_flop, wtsd, wwsf, wsd):

    * ``saw_flop``: opportunity = every dealt-in player (seated with a name
      at hand start); success = the player made no FOLD on Street.PREFLOP.
    * ``wtsd``: opportunity = saw-flop players (no preflop fold); success =
      never FOLDed in the whole hand AND at hand end at least two players
      never folded (river-fold-ending hands excluded; all-in runouts count).
    * ``wwsf`` / ``wsd``: gated by ``outcome_available``, which is ALWAYS
      False in pure replay -> ZERO matches, fail-closed no-sample.

    HAND_LEVEL_ANCHOR: ``action_index`` is the index of the hand's LAST
    non-POST action and ``street`` is that action's street (the last street
    with a decision); ``heads_up`` = dealt-in count == 2.
    """
    anchor_index, anchor_street = _hand_anchor(actions)
    dealt_in = tuple(
        name
        for _seat, name in sorted(
            (seat_of[name], name) for name in seat_of
        )
    )
    preflop_folders = {
        action.actor
        for action in actions
        if action.street is Street.PREFLOP and action.kind is ActionKind.FOLD
    }
    folders = {
        action.actor for action in actions if action.kind is ActionKind.FOLD
    }
    never_folded_count = sum(1 for name in dealt_in if name not in folders)
    heads_up = len(dealt_in) == 2

    def hand_match(name, stat_id, succeeded):
        return OpportunityMatch(
            stat_id=stat_id,
            actor=name,
            street=anchor_street,
            action_index=anchor_index,
            succeeded=succeeded,
            heads_up=heads_up,
            dimensions={
                "position": positions[seat_of[name]],
                "in_position": _IN_POSITION_NA,
                "pot_type": pot_type,
            },
        )

    matches = []
    for name in dealt_in:  # saw_flop: one match per dealt-in player
        matches.append(hand_match(name, "saw_flop", name not in preflop_folders))
    for name in dealt_in:  # wtsd: one match per saw-flop player
        if name in preflop_folders:
            continue
        matches.append(
            hand_match(
                name,
                "wtsd",
                name not in folders and never_folded_count >= 2,
            )
        )
    # wwsf / wsd: outcome_available is always False in pure replay -> no
    # matches (fail-closed no-sample); wiring outcome data later requires a
    # new data contract AND a POSTFLOP_DEFINITIONS_VERSION bump.
    return tuple(matches)


def _evaluate_postflop_matches(table, blinds, actions, *, button_seat):
    """Replay #2: all postflop catalog matches for one hand, in fixed order."""
    seats = [seat.number for seat in table.seats]
    positions = build_positions(seats, button_seat)  # fail closed first
    name_to_seat = {
        player.name: seat.number for player, seat in zip(table.players, table.seats)
    }
    order_seats = _postflop_acting_order(seats, button_seat)
    stack_amount = {player.name: player.stack.value for player in table.players}
    pot_type = _pot_type_of(actions)
    seat_of = dict(name_to_seat)  # name -> seat number
    snapshots, _result = StateEngine.replay(
        table, blinds, actions, button_seat=button_seat
    )
    matches = []
    for snapshot in snapshots:
        if not is_decision_opportunity(snapshot):
            continue  # D3 exclusions; terminal snapshots contribute nothing
        point = _enrich_point(
            snapshot, actions, positions, name_to_seat, pot_type, order_seats,
            stack_amount,
        )
        for stat_id in _DECISION_STAT_ORDER:
            matcher = _MATCHERS.get(stat_id)
            if matcher is None:
                continue  # staged street batch; matcher lands with its batch
            match = matcher(point)
            if match is not None:
                matches.append(match)
    matches.extend(
        _hand_level_matches(table, actions, positions, seat_of, pot_type,
                            order_seats)
    )
    return tuple(matches)


def evaluate_postflop_hand(table, blinds, actions, *, button_seat):
    """Combined pinned-six + postflop-catalog evaluation for one hand.

    Two-replay composition (pure/deterministic/no-IO): replay #1 via the
    frozen ``poker.stats.evaluate_hand`` (pinned six, listed FIRST in the
    combined ``matches``) and replay #2 via ``_evaluate_postflop_matches``
    (22 decision-point postflop definitions in fixed registry order per
    decision point, then the hand-level showdown family). Neither replay
    mutates any input; the result is a frozen ``PostflopEvaluation`` and
    byte-identical re-runs produce identical matches.

    Fail-closed boundaries: non-``TableMetadata``/``BlindAnteConfig``
    arguments raise TypeError; a non-(list/tuple) ``actions`` raises
    TypeError; an unknown button seat raises ValueError via
    ``features.build_positions`` BEFORE any replay; illegal hands propagate
    the engine's replay errors (fix the fixture, never the rule).
    """
    if not isinstance(table, TableMetadata):
        raise TypeError(
            "table must be a TableMetadata, got %s" % type(table).__name__
        )
    if not isinstance(blinds, BlindAnteConfig):
        raise TypeError(
            "blinds must be a BlindAnteConfig, got %s" % type(blinds).__name__
        )
    if not isinstance(actions, (list, tuple)):
        raise TypeError(
            "actions must be a list or tuple of canonical Action instances"
        )
    pinned = evaluate_hand(table, blinds, actions, button_seat=button_seat)
    catalog_matches = _evaluate_postflop_matches(
        table, blinds, actions, button_seat=button_seat
    )
    return PostflopEvaluation(
        matches=pinned.matches + catalog_matches,
        aggression_factors=_aggression_tallies(table, actions),
    )


def postflop_counts(matches):
    """Zero-filled {stat_id: StatCount} over the full 49-def registry."""
    counts = {
        definition.stat_id: StatCount(definition.stat_id, 0, 0)
        for definition in list_postflop_definitions()
    }
    for match in matches:
        if match.stat_id not in counts:
            raise ValueError(
                "unknown statistic id in matches: %r" % (match.stat_id,)
            )
        count = counts[match.stat_id]
        counts[match.stat_id] = StatCount(
            match.stat_id,
            count.successes + (1 if match.succeeded else 0),
            count.opportunities + 1,
        )
    return counts


def postflop_stat_rates(counts):
    """{stat_id: StatRate} joining counts to definitions.

    Every rate carries the definition's ``definition_version``; a missing
    count for a registry id fails closed (ValueError); ``raw_rate`` is
    ``None`` on zero opportunities (never ``0.0``).
    """
    rates = {}
    for definition in list_postflop_definitions():
        try:
            count = counts[definition.stat_id]
        except (KeyError, TypeError):
            raise ValueError(
                "postflop_stat_rates requires a count for every registry id; "
                "missing %r" % (definition.stat_id,)
            ) from None
        rates[definition.stat_id] = StatRate(
            definition.stat_id,
            definition.definition_version,
            count.successes,
            count.opportunities,
            count.rate(),
        )
    return rates


def _aggression_tallies(table, actions):
    """Pure per-player BET/RAISE/CALL tallies over FLOP+TURN+RIVER (P8).

    Every seated player gets a frozen :class:`AggressionFactor` row in
    ascending seat order (deterministic); players without postflop actions
    carry zero tallies (``af is None`` — no-sample).
    """
    seat_of = {
        player.name: seat.number for player, seat in zip(table.players, table.seats)
    }
    tallies = {player.name: [0, 0, 0] for player in table.players}
    for action in actions:
        if action.street not in _POSTFLOP_STREETS:
            continue
        if action.kind is ActionKind.BET:
            tallies[action.actor][0] += 1
        elif action.kind is ActionKind.RAISE:
            tallies[action.actor][1] += 1
        elif action.kind is ActionKind.CALL:
            tallies[action.actor][2] += 1
    return tuple(
        AggressionFactor(name, bets, raises, calls)
        for name, (bets, raises, calls) in sorted(
            tallies.items(), key=lambda item: seat_of[item[0]]
        )
    )


def aggression_factors(table, blinds, actions, *, button_seat):
    """NON-StatRate aggression factor per player (PIN SHEET P8).

    Pure per-player tallies over FLOP+TURN+RIVER from the action sequence;
    returns a frozen tuple of :class:`AggressionFactor` in ascending seat
    order. ``af = (bets + raises) / calls`` with the divide-by-zero rule
    FAIL-CLOSED: ``calls == 0`` -> ``af is None`` (even when aggression >
    0), which also covers the no-sample case (no postflop actions).

    Fail-closed boundaries: non-``TableMetadata``/``BlindAnteConfig``
    arguments raise TypeError; a non-(list/tuple) ``actions`` or a
    non-``Action`` element raises TypeError.
    """
    if not isinstance(table, TableMetadata):
        raise TypeError(
            "table must be a TableMetadata, got %s" % type(table).__name__
        )
    if not isinstance(blinds, BlindAnteConfig):
        raise TypeError(
            "blinds must be a BlindAnteConfig, got %s" % type(blinds).__name__
        )
    if not isinstance(actions, (list, tuple)) or any(
        not isinstance(action, Action) for action in actions
    ):
        raise TypeError(
            "actions must be a list or tuple of canonical Action instances"
        )
    return _aggression_tallies(table, actions)
