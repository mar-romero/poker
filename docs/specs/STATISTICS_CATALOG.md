# Statistics Catalog and Query Model

## Design rule
A statistic is not just a percentage. Canonical definition:

`Stat = Measure(OpportunityPredicate, SuccessPredicate, Dimensions, DefinitionVersion)`

Every result exposes at least: successes/numerator, opportunities/denominator, raw rate, definition version, filters, sample window, and optional posterior estimate/credible interval. Contextual variants are produced by dimensions instead of creating a bespoke code path for every combination.

## Core dimensions
Player/hero position; opponent position; heads-up/multiway; players dealt/players to flop; effective-stack bucket and raw stack; table size; blind/ante structure; pot type (limped/SRP/3BP/4BP/5BP); initiative; facing action and prior action sequence; IP/OOP; street; board texture; turn/river transition; bet/raise sizing bucket and raw fraction; number of bets/raises; all-in state; showdown state; session/recent/lifetime window; player archetype/cohort; rake/stake configuration.

## Preflop base measures
- Hands / opportunities / voluntarily-put-money-in-pot (VPIP)
- PFR and open-raise (RFI) by position
- limp, open-limp, over-limp, limp/fold, limp/call, limp/raise
- iso-raise and response to isolation
- cold-call and cold 4-bet
- 3-bet, 3-bet vs open, 3-bet vs position, 3-bet IP/OOP
- fold/call/4-bet vs 3-bet
- 4-bet, 4-bet range/frequency, fold/call/5-bet vs 4-bet
- 5-bet/jam where applicable
- squeeze, fold/call/back-raise vs squeeze
- steal attempt by CO/BTN/SB and composite steal
- SB/BB fold/call/3-bet vs steal by opener position
- BB defense vs each position; defend by call vs 3-bet
- SB complete/raise/fold vs unopened pot; SB-vs-BB dynamics
- blind-vs-blind limp/stab/raise trees
- shove/open-jam and response by effective stack
- raise size distributions and position-conditioned sizing

### Implemented preflop catalog (task POKER-STATS-PREFLOP-001; additive)

Implemented in `src/poker/stats/catalog/preflop.py`, evaluated purely over
`StateEngine.replay` artifacts (two-replay composition with the frozen
`poker.stats.evaluate_hand`; no IO, deterministic). The 17 new definitions
live under the independent constant `PREFLOP_DEFINITIONS_VERSION = '1.0.0'`
(parallel to — never merged with — the frozen six-definition registry in
`poker.stats.definitions`, `DEFINITIONS_VERSION = '1.0.0'`; the pinned six
are reused by identity, not re-declared). Combined registry: 23 preflop stat
ids in fixed order.

Implemented stat IDs (opportunity predicate → success):

- `vpip`: actor's FIRST non-excluded preflop decision → CALL or RAISE (a BB
  check is never a success; re-opened second decisions are never
  opportunities).
- `pfr`: same opportunity → RAISE. PIN: limp-then-raise is NOT a PFR success
  (the raise occurs at a re-opened decision, excluded by the gate).
- `rfi`, `open_limp`: unopened (rc == 0, cc == 0) → RAISE / CALL.
- `sb_complete`: unopened, position SB → CALL (intentionally also matches
  `open_limp` at the same decision point — one decision point may carry
  matches for several stats).
- `over_limp`, `iso_raise`: limped (rc == 0, cc >= 1) → CALL / RAISE.
- `fold_to_iso`, `call_to_iso`: rc == 1, cc >= 1 → FOLD / CALL;
  `opener_position` = iso-raiser (last preflop raiser).
- `cold_call`: rc == 1, cc == 0 → CALL; `opener_position` = lone opener.
- `four_bet`: rc == 2 (regardless of cc) → RAISE.
- `five_bet`, `fold_to_four_bet`, `call_to_four_bet`: rc == 3 → RAISE /
  FOLD / CALL; `opener_position` = last preflop raiser (the 4-bettor).
- `squeeze`: rc == 1, cc >= 1 → RAISE.
- `fold_to_squeeze`, `call_to_squeeze`: rc == 2, cc >= 1 → FOLD / CALL;
  `opener_position` = squizzer (last preflop raiser).

Every result is exposed as a frozen `StatRate` with `successes`,
`opportunities`, `raw_rate` (None on zero opportunities — never shown as
0.0) and `definition_version`. Every definition is machine-readable via
`preflop_definitions_to_dict()` (`predicate_spec` / `success_spec` /
`dimensions` / `exclusions`) under a CLOSED predicate vocabulary.

Documented pinned divergences (tracker-convention, recorded not silent):

- `fold_to_three_bet` keeps its FROZEN semantics from
  `poker.stats.definitions`: a FOLD facing a LONE open (rc == 1, cc == 0);
  re-opened decisions (rc >= 2) match nothing there.
- `pfr` first-decision pin (above): limp-then-raise is never a PFR success.
- POSITIONS is the lossy analytics vocabulary of
  `poker.features.schema.build_positions`: interior seats beyond UTG/CO
  collapse UTG+1..HJ into `MP`; no IP/OOP dimension is derived.
- FACING_ACTIONS `facing-4bet+` is an AGGREGATION LABEL only: the predicate
  vocabulary keys on exact same-street raise counts, so a fold facing a
  5-bet (rc == 4) matches no response statistic.
- Composite steal (CO/BTN/SB attempt) is the AGGREGATION of the single
  pinned `steal` definition over its `position` dimension — not a separate
  code path.

DEFERRED (explicitly out of scope for this task, with rationale):

- All-in/open-jam measures and effective-stack-conditioned responses: the
  D3 exclusion rule keeps facing-all-in decisions as generic opportunities,
  but no all-in-aware predicates (jam/shove-over/facing-shove-by-stack) are
  defined yet; adding them requires a new definition version.
- Raise-size distributions and quantiles: sizing is out of the frequency
  evaluator's scope (see "Sizing distributions"); needs raw pot-before
  conventions and bucket governance.
- IP/OOP dimension: POSITIONS deliberately carries no in-position flag;
  would require a definition-version bump and a new dimension.
- Posterior/Bayes estimates and credible intervals: display layer over
  aggregated counts (see "Sample and uncertainty display"), not a
  per-hand evaluation concern.
- DSL aggregation: generated-stat composition (e.g. "BB fold vs BTN open,
  80-120bb") is downstream of these definitions and belongs to the DSL
  task.

## Implemented postflop catalog (task POKER-STATS-POSTFLOP-001; additive)

Implemented in `src/poker/stats/catalog/postflop.py`, sibling of
`preflop.py` inside the `poker.stats.catalog` NAMESPACE package (no
`__init__.py`), evaluated purely over `StateEngine.replay` artifacts
(two-replay composition with the frozen `poker.stats.evaluate_hand`; no IO,
deterministic). The 26 new definitions live under the independent constant
`POSTFLOP_DEFINITIONS_VERSION = '1.0.0'`; the frozen six-definition registry
(`DEFINITIONS_VERSION = '1.0.0'`) and the preflop 17
(`PREFLOP_DEFINITIONS_VERSION = '1.0.0'`) are reused BY IDENTITY, never
re-declared. Combined registry: 49 stat ids in fixed order (6 pinned + 17
preflop + 26 postflop); `evaluate_postflop_hand` emits the pinned six FIRST,
then per-decision-point postflop matches, then the hand-level showdown
matches.

Implemented stat IDs (opportunity predicate → success):

- `donk_bet`: flop BET, flop rc == 0, actor ≠ preflop final aggressor (the
  aggressor must exist and be active; limped pots have no donk) → BET.
- `fold_to_donk` / `call_to_donk` / `raise_to_donk`: flop rc == 1, the flop
  bettor exists and is NOT the preflop final aggressor, actor IS the
  preflop final aggressor → FOLD / CALL / RAISE.
- `flop_stab`: flop BET, rc == 0, cc == 0, ≥ 1 prior flop action with ALL
  prior flop actions CHECKs (checked to); the first flop action of the
  street is never a stab opportunity; a checked-to c-bet is also a stab →
  BET.
- `flop_check_raise`: flop rc == 1, actor checked earlier this street and
  is not the street bettor (a raise without a prior check matches nothing)
  → RAISE.
- `call_to_cbet` / `raise_to_cbet`: flop rc == 1, the flop bettor IS the
  preflop final aggressor, actor ≠ bettor (the frozen `fold_to_cbet` stays
  the FOLD twin) → CALL / RAISE.
- `delayed_cbet`: turn BET, turn rc == 0, the flop ended checked through
  (no BET/RAISE anywhere on the flop prefix), actor = preflop final
  aggressor → BET.
- `turn_probe`: same line, actor ≠ preflop final aggressor (aggressor must
  exist; limped pots have no probe) → BET.
- `turn_barrel`: turn BET, turn rc == 0, actor = the flop's last aggressor
  (`same_street_last_aggressor` over the FULL prefix) → BET.
- `fold_to_turn_barrel` / `call_to_turn_barrel` / `raise_to_turn_barrel`:
  turn rc == 1, the turn bettor IS the flop's last aggressor, actor ≠
  bettor (bets by non-flop-aggressors match nothing) → FOLD / CALL / RAISE.
- `river_triple_barrel`: river BET, river rc == 0, actor = the last
  aggressor on BOTH flop and turn (a flop aggressor who missed the turn
  bet matches nothing) → BET.
- `fold_to_river_bet` / `call_to_river_bet` / `raise_to_river_bet`: river
  rc == 1, actor ≠ street bettor (unkeyed to the earlier-street line) →
  FOLD / CALL / RAISE.
- `bet_freq` / `raise_freq` / `call_freq` / `fold_freq`: EVERY
  non-D3-excluded postflop decision on FLOP/TURN/RIVER is an opportunity
  for all four (checks/folds are failed opportunities); success = the
  decided action kind is BET / RAISE / CALL / FOLD; the `street` dimension
  distinguishes the streets.
- `saw_flop` / `wtsd` / `wwsf` / `wsd`: HAND-LEVEL measures below.

Street-specific semantics: evaluation is PER DECISION POINT (D5 grain: one
decision point may carry matches for several stats, never two of the same
stat_id); the D3 exclusion rule applies to every decision-point
opportunity; a postflop BET counts as the street's first raise-level
action (rc accounting); re-opened decisions are distinct decision points.

HAND_LEVEL_ANCHOR (showdown family): these are NOT decision-point
statistics. One `OpportunityMatch` per eligible player; `action_index` is
the index of the hand's LAST non-POST action and `street` is that action's
street (the last street with a decision — for truncated or all-in preflop
hands this is PREFLOP); `heads_up` = dealt-in count == 2. Asserted by
tests.

IP/OOP dimension (`in_position`): the postflop acting order is the seated
clockwise order from the button EXCLUDING the button, button LAST
(`clockwise[1:] + [clockwise[0]]` from `build_positions`' clockwise list).
The actor is in position versus a unique reference opponent iff its seat
index in that order is greater. Heads-up degenerate: order `[BB, BTN]`, so
the BTN(=SB) is IP postflop and BB is OOP. Reference opponents: response
stats (donk/barrel/river-bet/cbet responses, flop_check_raise) → the
street bettor; `donk_bet`, `delayed_cbet`, `turn_probe` → the preflop
final aggressor; `turn_barrel` → the flop's last aggressor;
`river_triple_barrel` → the flop+turn aggressor; none for `flop_stab`,
the frequency family and the hand-level family (value 'NA'). When the
pinned reference identity IS the actor himself (`delayed_cbet`,
`turn_barrel`, `river_triple_barrel` re-aggression) there is no DISTINCT
reference opponent and `in_position` is 'NA' (recorded not silent).
Preflop IP/OOP stays deferred as recorded in the preflop section.

`pot_type` dimension: frozen `build_pot_type` over the hand's preflop
voluntary kinds (all PREFLOP actions excluding POST); values in the closed
`POT_TYPES` vocabulary; `'3bet+'` is the AGGREGATION LABEL covering 4bet+
pots (finer split deferred).

`sizing` dimension: frozen `build_sizing_bucket` exactly per the
`poker.features.materialize` precedent: `pot_before = int(snapshot.pot)`;
street-scoped `in_front` from `normalize_contributions` over the
same-street prefix; delta via `poker.engine.rules.amount_delta` (impossible
TOTAL_TO histories fail closed); `remaining` from the snapshot's
`effective_stack`. Attempt stats carry the actor's own decided-action
bucket; response stats carry the FACED street bet's bucket (the bettor's
action located in the prefix, computed with the bettor's in_front /
remaining / pot-before from the same prefix rules); FOLD/CHECK share the
amountless 'check' bucket.

Showdown inclusion rules (exact):

- `saw_flop`: opportunity = every dealt-in player (seated with a name at
  hand start); success = no FOLD on Street.PREFLOP. Whether the flop was
  actually dealt is not observable in pure replay (no board data), so the
  mechanical no-preflop-fold rule is the fail-closed observable
  approximation: preflop all-in runouts COUNT for the non-folder
  (recorded not silent).
- `wtsd`: opportunity = saw-flop players; success = the player never
  FOLDed in the whole hand AND at hand end ≥ 2 players never folded.
  River-fold-ending hands are excluded: the folder AND the remaining
  player carry failed opportunities, never successes. All-in runouts count.
- `wwsf` / `wsd`: opportunities/successes require outcome data
  (`outcome_available`), which is ALWAYS False in pure replay (the
  engine's `StateResult` carries no winners, no showdown participants and
  no amount-won; the HAND_HISTORY_CONTRACT forbids synthesis) → ZERO
  matches, fail-closed no-sample (`raw_rate` None, never 0%). Future 'won'
  inclusion rules (documented in the definitions): a saw-flop player
  counts as won when wired outcome data records a positive amount won for
  that player in this hand (uncalled-return-only wins included; split pots
  count once per winning player); `wsd` additionally requires the
  went-to-showdown eligibility. Wiring outcome data requires a NEW DATA
  CONTRACT and a `POSTFLOP_DEFINITIONS_VERSION` bump.

Aggression factor (AF, NON-StatRate measure): `AggressionFactor` (frozen)
per player with pure BET/RAISE/CALL tallies over FLOP+TURN+RIVER in
ascending seat order, exposed via `aggression_factors` and carried on
`PostflopEvaluation.aggression_factors`. `af = (bets + raises) / calls`;
`calls == 0` → `af = None` (divide-by-zero fail-closed even when
aggression > 0); no postflop actions → `af = None` (no-sample).

DEFERRED (explicitly out of scope for this task, with rationale):

- Finer flop sizing buckets (≤25% / 25-40% / 40-60% / 60-90%) and raw
  bet-size fractions: the closed `SIZING_BUCKETS` vocabulary would need a
  new FEATURES-governed vocabulary plus raw-fraction retention.
- Board-class conditioning (texture/carbon/card classes): the engine's
  board scope is out of engine scope by design.
- Turn/river card-class barrel conditioning (blank/overcard/flush-
  completing, etc.): requires board data.
- River overbet / block-bet / check-raise / donk subfamilies and
  fold-to-stab: additional closed definitions; adding them requires a new
  definition version.
- bb/100 and positional bb/100: no amount-won/stakes data in replay.
- All-in adjusted EV: never fabricated without equity/state data.
- Posterior/Bayes estimates and credible intervals: display layer over
  aggregated counts, not a per-hand evaluation concern.
- DSL aggregation: generated-stat composition, downstream of these
  definitions.

Version constants: `DEFINITIONS_VERSION = '1.0.0'` (frozen six),
`PREFLOP_DEFINITIONS_VERSION = '1.0.0'` (preflop 17) and
`POSTFLOP_DEFINITIONS_VERSION = '1.0.0'` (postflop 26) are independent;
any semantics change creates a NEW version constant and never silently
merges historical aggregates.

## Flop base measures
- c-bet, c-bet IP/OOP, in SRP/3BP/4BP and multiway
- c-bet by sizing (<=25%, 25-40%, 40-60%, 60-90%, pot, overbet; retain raw size)
- fold/call/raise vs c-bet by size and board class
- check-raise opportunity/frequency and response to check-raise
- donk bet, donk/fold, donk/call, donk/3bet
- probe/stab after missed c-bet where definitions apply
- float / call-flop-then-bet-turn after check
- flop bet when checked to, check-back, fold-to-stab
- continuation after preflop 3bettor/caller roles
- aggression frequency and factor components

## Turn base measures
- turn barrel after flop c-bet; give-up/check
- fold/call/raise vs turn barrel
- delayed c-bet after flop check-back
- probe turn after flop checked through / missed c-bet
- second barrel by turn-card class (blank, overcard, pair, flush/straight completing, etc.)
- turn check-raise / donk / block sizing / overbet
- flop-call-turn-fold and flop-call-turn-continue line metrics

## River base measures
- triple barrel; river give-up; river bet after prior checks
- fold/call/raise vs river bet by size
- river overbet, pot bet, block bet, check-raise, donk
- bet-to-showdown value/bluff observed classifications when cards are revealed (do not infer hidden bluff truth as fact)
- bluff-catch call outcomes with explicit revealed-card subset caveat
- missed-draw bluff candidates only as modeled/inferred metrics, never observed truth without showdown

## Showdown / outcome measures
- WTSD (went to showdown) with exact saw-flop eligibility definition
- W$SD (won money at showdown)
- WWSF (won when saw flop)
- showdown/non-showdown result split
- bb/100, positional bb/100, session result, standard error/variance
- all-in outcome fields only when the required equity/state data exists; never fabricate all-in adjusted EV

## Aggression / line measures
- bet%, raise%, call%, fold% by street/opportunity
- aggression factor `AF = (bets + raises) / calls` with divide-by-zero handling
- aggression frequency with explicitly defined denominator
- double/triple barrel, check-call/check-raise sequences, delayed lines, probe sequences
- raise-c-bet then continue, bet-fold, raise-fold, bet-call, bet-3bet frequencies
- overbet frequencies by street and spot

## Sizing distributions
Store raw bet/raise amount, pot fraction under an explicit pot-before-action convention, geometric size context, and canonical buckets. Statistics should support quantiles/mean/median as well as frequency by bucket.

## Board-conditioned dimensions
Paired/unpaired; monotone/two-tone/rainbow; high-card band; connectedness; straight-density; flush-density; static/dynamic heuristic classes; turn/river card pair/overcard/undercard/flush-complete/straight-complete; nut/range advantage values only when produced by an explicit model.

## Sample and uncertainty display
For any binomial frequency, support raw `x/n`, Beta posterior mean/interval, population prior identity, recent/session/lifetime split, and recency effective sample size. Never show `0%` for `0 opportunities`; use unavailable/no-sample.

## Generated-stat examples
The DSL must express all of these without new SQL/code paths:
- BB fold vs BTN open, 80-120bb, heads-up pot, last 90 days
- BTN flop c-bet 25-40% pot in SRP vs BB on A-high rainbow boards
- OOP turn check-raise after flop check-call on flush-completing turns
- River fold vs 125%+ overbet in 3-bet pots, filtered by effective stack at flop
- SB 3-bet vs BTN open for current session vs lifetime, with posterior interval

## Definition governance
Every base stat has a stable ID, version, description, opportunity predicate, success predicate, legal exclusions, and golden fixtures. Definition changes create a new version and must not silently merge historical aggregates produced by incompatible definitions.
