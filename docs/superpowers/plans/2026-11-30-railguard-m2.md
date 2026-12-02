# Railguard M2 (realistic world) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the minimal M1 world with the spec's realistic synthetic world: retail and business behaviour, fraud injectors, delayed and missing labels, and structuring drift. Add the data report, the 25-feature spec with its reference implementation, the shared rule set R001–R005, and a rules-only baseline measured on matured labels. `make demo-m2` shows it all, and the live pipeline keeps running.

**Architecture:**
- `rg-sim generate` builds the world one day at a time. Normal flows are vectorised with numpy. Fraud incidents are planned when they start and their payment chains are placed into future day buckets. Account balances are updated at the end of each day.
- Each day is sorted and written as its own Parquet part, and the parts are then streamed into one `payments.parquet`.
- `rg_features.reference` is a plain Python pass over payments in `(created_at, uetr)` order, and the source of truth for every feature. A brute-force oracle in the tests checks it.
- `contracts/rules/rules.v1.yaml` gains a small condition grammar that Python and Java both read. Python evaluates every condition now. Java evaluates amount and mode conditions now, and feature conditions from M4.

**Tech Stack:** Python 3.12 (numpy, polars, matplotlib, jinja2, hypothesis), Java 21 for the rule grammar only, Kafka for the label replay.

**Spec:** `RAILGUARD_SPEC.md` §3.5, §3.6, §7.1–§7.9, §8.1, §8.2, §8.4 (maturity only), §8.5 (rules-only baseline only), §9.6 and §14 M2. Read it with the roadmap's Global Constraints in `docs/superpowers/plans/2026-11-30-railguard.md` and gaps G7, G8 and G9 there.

## Global Constraints

Everything in the roadmap's and the M1 plan's Global Constraints still applies.

- **Branch and merge.** Work on `m2-realistic-world`. Merge locally with `git merge --no-ff`, push only when Anirud asks, and add no AI attribution.
- **Determinism.** The same config and seed must give byte-identical `accounts.parquet`, `payments.parquet`, `labels.parquet` and `manifest.json`. Every random draw comes from one `np.random.default_rng(seed)`, in a fixed order.
- **Money.** Cents are always `int64`. A payment is never under 1 cent. Balances never go below 0.
- **Ground truth.** Columns starting `gt_` may be read only in `rg_sim/**`, `rg_train/honesty.py` and the tests of those modules (gap G8). Training, validation and monitoring code never reads them.
- **Time.** Simulator, feature and label code runs on event time only. A sim day is a UTC day, and day 1 starts at `config.start`.
- **Fictional names.** Institutions are 901–915. Retail accounts are named `SIM PERSON n` and business accounts `SIM MERCHANT n`. No realistic names anywhere, including remittance text.
- **Feature spec v1.** It's created here and may change until the end of M4. After M4 it's frozen (§8.1).
- **Ingest unchanged.** No new pacs.008 element and no DLQ change. Every simulated payment must still pass the M1 ingest.
- **Earlier milestones keep working.** `make demo-m1` and `make e2e` must still pass at the end of M2.

## Decisions taken in this plan

Task 11 records these in ADR-006 and PROGRESS.

**D1. Normal behaviour (§7.3).**
- **Payment rates.** The config's `retail_payments_per_day_mean` and `business_payments_per_day_mean` are each account's total outgoing payments per day, so scheduled payments and discretionary payments together hit the mean.
- **Retail accounts.**
  - Each has an employer, a business chosen Zipf-weighted, and is paid biweekly (60%) or monthly (40%) on business days.
  - Bills: rent (60% of accounts, monthly around day 1), utilities (around day 15) and phone (around day 20), each to a fixed business payee with near-constant amounts.
  - Discretionary payments are 40% person-to-person, to a friend set of 3 to 20 with Zipf weights, and 60% purchases from merchants.
  - About 0.3% of payments are large one-offs (kept from M1).
- **Business accounts.** They pay payroll to their employees on the same schedule, and pay a supplier set of 3 to 15 businesses. Customer inflows are the retail purchases.
- **Amounts.** Lognormal, with a per-account location and spread for each payment type.
- **Timing.** The M1 diurnal curve in local time, plus a weekly curve: bills and payroll on business days, purchases busier at weekends.
- **New payees.** Each account adds a new payee at `new_payee_rate_per_month`.
- **New accounts.** `new_accounts_per_day` accounts open each day. An account makes and receives payments only from its open day.
- **Balances.** The opening balance is lognormal, and balances are approximate: updated at each day's close and floored at 0. An ATO drain reads the balance as it stood at the start of the compromise day.

**D2. Fraud (§7.5 and §7.7).** Each injector is its own module with a docstring that describes the real-world pattern.
- **Mule rings.** `mule_rings` rings of 3 to 15 members, about half of them accounts opened during the run (a ring can use a member only once it's open), plus a cash-out account at a different institution from the ring's entry account.
  - Proceeds pass from hop to hop: each hop forwards 80–98% of what it received, 5 to 90 minutes later, split into 1 to 3 payments, for 2 to 4 hops in total, then to cash-out.
  - Every hop payment is labelled `MULE`.
- **ATO.** Each month, each open account is compromised with probability `ato_monthly_prob`. Between 2 and 48 hours later, it makes 1 to 6 payments, minutes apart and more likely at night, to 1 to 3 entry accounts of one ring that it has never paid. The payments total 50–95% of the balance and carry short generic remittance text. They're labelled `ATO`, and the proceeds then go through the ring. A victim with no balance makes no payments, but the incident still counts in the observed-rate check.
- **APP scams.** Each month, each retail account is scammed with probability `app_scam_monthly_prob`. It makes 1 to 3 daytime payments to a new payee (a ring entry account), each 3 to 20 times its median payment. Amounts are rounded to $100 with probability 0.5, and the remittance text comes from the spec's three templates. They're labelled `APP_SCAM`, and the proceeds go through a ring.
- **Drift.** Once `drift.enabled` is set and `sim_day >= drift.start_day`, new proceeds go to structuring rings instead. These are a batch of accounts recruited 1 to 7 days before `start_day`, at the institution with the fewest mule members.
  - Each hop forwards in pieces of 90–99% of the R001 amount threshold ($4,500 to $4,950), across 3 to 6 hops.
  - Those payments are labelled `STRUCTURING`.
- **Scenario IDs.** `gt_scenario_id` is the incident ID (`ATO-000012`, `APP-000003`, ...) on every payment in its chain.
- **Run edges.** A payment that would fall after the last day is dropped, together with its label.

**D3. Labels (§7.6).**
- **Reporting.** A fraud payment is reported with probability `report_prob[type]`.
- **Delay.** Lognormal, with median `report_delay_days_median[type]` and sigma 0.6, capped at `report_delay_days_max` days.
- **Fields.** `labelled_at = created_at + delay`, with milliseconds. The source is `CUSTOMER_REPORT` for ATO and APP_SCAM, and `INVESTIGATION` for MULE and STRUCTURING.
- **Labels after the last day** are kept in `labels.parquet`, because a bank keeps learning about old fraud. Replay sends only the labels inside the requested day range.

**D4. Rule grammar (G7).** `rules.v1.yaml` becomes:

```yaml
version: v1
rules:
  - {id: R000, role: skeleton, outcome: HOLD, code: AMOUNT_HIGH,
     when: [{input: amount_cents, gte: 1000000}]}
  - {id: R001, role: fraud, outcome: HOLD, code: NEW_PAYEE_HIGH_AMOUNT,
     when: [{input: dbt_new_payee, eq: 1}, {input: amount_cents, gte: 500000}]}
  - {id: R002, role: fraud, outcome: HOLD, code: MANY_NEW_PAYEES,
     when: [{input: dbt_new_payees_24h, gte: 4}]}
  - {id: R003, role: fraud, outcome: HOLD, code: YOUNG_ACCOUNT,
     when: [{input: dbt_age_days, lt: 2}, {input: amount_cents, gte: 100000}]}
  - {id: R004, role: fraud, outcome: HOLD, code: FAST_FORWARDING,
     when: [{input: dbt_in_sum_log_1h, gt: 0}, {input: dbt_secs_since_last_in, gte: 0},
            {input: dbt_secs_since_last_in, lt: 1800}, {input: dbt_new_payee, eq: 1},
            {input: amount_share_of_inflow_1h, gte: 0.8}]}
  - {id: R005, role: fail_safe, outcome: HOLD, code: FAIL_SAFE_REVIEW,
     when: [{input: mode, eq: RULES_ONLY}, {input: amount_cents, gte: 300000}]}
```

- **Conditions.** Each one has a single `input` and exactly one comparator: `eq`, `lt`, `lte`, `gt` or `gte`. Every condition in a rule must hold for the rule to fire.
- **Inputs.** `amount_cents`, `mode`, any feature name, or `amount_share_of_inflow_1h`. That last one is `amount_cents / (expm1(dbt_in_sum_log_1h) * 100)`, and it's undefined (the rule doesn't fire) when the inflow is 0.
- **R004's extra guard.** `dbt_secs_since_last_in >= 0` keeps the −1 sentinel from passing `< 1800`.
- **Rules-only baseline.** It uses the `fraud` rules (R001–R004). R000 is the M1 skeleton, and R005 is the outage fail-safe, which deliberately over-holds.
- **Java.** It parses the full grammar now. A rule that needs a feature can't fire until features exist in M4. That leaves R000 live, and also R005, because the scorer still decides in `RULES_ONLY` mode. Spec §9.4 says that in rules-only mode R005 holds every payment of $3,000 or more, so M1's "RULES_ONLY without R005" stub goes away. Anirud confirmed on 1 Dec 2026 that R005 applies from M2; it adds holds to the M1 demo.

**D5. Features (§8.1).** The definitions are in Task 8. The ones that need precision:
- **Window order.** A window counts earlier events by `(event_time_ms, uetr)` order, excluding the current payment.
- **First seen.** "First seen" includes the current event, so an account seen for the first time has age 0.
- **Fractional values.** Ages are fractional days, and "seconds since" values are fractional seconds at millisecond precision.
- **Medians.** For an even count, the median is the mean of the two middle values.
- **Remittance keywords.** `remit_keyword` splits the upper-cased text on anything that isn't A–Z or 0–9 and matches whole tokens against the list in `features.v1.yaml`.

**D6. Maturity (§7.6, §8.4).** As-of time `T = start + as_of_day × 24h`.
- A payment is matured if `T - created_at >= maturity_days`.
- A matured payment is fraud if it has a label with `labelled_at <= T`, and legitimate otherwise.
- Payments that aren't matured are excluded.
- Because the dev world has only 30 days, the M2 demo uses `as_of_day = days + maturity_days` (60): every payment is matured, using labels known by then.

**D7. Generation at full scale (G9).**
- Strings (UETRs, IDs, names) are built per day with polars expressions, never per row in Python.
- Each day is written to `parts/day-NNN.parquet`, and those parts are streamed into `payments.parquet` (`pl.scan_parquet(...).sink_parquet(...)`), which keeps memory bounded.
- The parts are deleted after the merge.
- Target: `full.yaml` (about 22M payments) in under 10 minutes. If it takes longer, report the real time and ask.

## Review Focus

1. **Equal timestamps.** A payment and an inflow on the same account at the same millisecond. The UETR tiebreak must decide window membership the same way in the generator's sort, the reference features and (later) the online scorer. Task 8 runs a hypothesis property test against the brute-force oracle on streams full of equal timestamps.
2. **Daylight saving.** `hour_local` and `is_night` around 2027-03-14 07:00Z (02:00 EST becomes 03:00 EDT, inside the full world), plus the weekly curve on that day. Task 8 pins those exact values.
3. **Accounts opened during the run.** An account's first appearance can be as a creditor, which starts its "first seen" clock, or as a debtor. A ring member must never pay or receive before its open day. Tests are in Tasks 2 and 8.
4. **Chains at the run's edges.** A mule chain that crosses midnight or runs past the last day must neither break the sort nor leave a label without its payment. Task 4 checks that every label's UETR is in `payments.parquet` and that no payment is outside the window.
5. **Empty balances.** An ATO on a zero-balance account (newly opened or already drained) must produce no payment rather than a 0-cent or negative one, and drains never exceed 95% of the balance. Task 3 tests this.

---

### Task 1: Config v2 and account population

**Files:**
- Modify:
  - `py/rg_sim/src/rg_sim/config.py`, to the full spec §7.2 schema (`accounts.business`, `new_accounts_per_day`, `behaviour.business_payments_per_day_mean`, `behaviour.new_payee_rate_per_month`, the `fraud` block and the `drift` block)
  - `sim/configs/dev.yaml` (§7.2 with the dev values: 30 days, 9,000 retail, 1,000 business)
  - `sim/configs/e2e.yaml` (dev values, 3 days)
- Create:
  - `sim/configs/full.yaml` (the §7.2 values exactly)
  - `py/rg_sim/src/rg_sim/population.py`
  - `py/rg_sim/tests/test_rg_sim_population.py`

**Interfaces:**
- Produces `build_population(config: SimConfig, rng: np.random.Generator) -> Population`. `Population` is a frozen dataclass of numpy arrays indexed by account number, with these fields:
  - `account_id: str`, `institution: int`, `is_business: bool`, `open_day: int` (0 for the initial population, `d` for accounts opened on day `d`)
  - `employer: int` (−1 for businesses), `pay_cycle_days: int` (14 or 30), `pay_anchor: int`
  - `friends` and `merchants`: padded index arrays with counts
  - `amount_mu` and `amount_sigma`: shape `[n, payment_type]`
  - `opening_balance_cents: int64`
- Payment types: `SALARY`, `RENT`, `UTILITY`, `PHONE`, `P2P`, `PURCHASE`, `SUPPLIER`, `ONE_OFF`, `FRAUD`.

- [ ] **Step 1: Write the failing tests**

- `test_full_config_matches_spec_values`: loading `full.yaml` gives `days == 120`, `accounts.retail == 90000`, `accounts.business == 10000`, `mule_rings == 60`, `report_prob["MULE"] == 0.5` and `drift.start_day == 100`.
- `test_config_rejects_unknown_keys_and_real_institutions`
- `test_population_sizes_and_open_days`: the account count is `retail + business + new_accounts_per_day * days`, initial accounts have `open_day == 0`, and new ones open in order.
- `test_every_retail_account_has_a_business_employer`
- `test_account_ids_and_names_are_fictional`: IDs match `^CA-9(0[1-9]|1[0-5])-\d{12}$` and names match `^SIM (PERSON|MERCHANT) \d+$`.
- `test_population_is_deterministic`

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_sim -q -k "config or population"`

Expected: errors.

- [ ] **Step 3: Implement the config and the population**

Update `tests/test_rg_sim_generate.py` and `tests/test_rg_sim_replay.py` to the new config shape. Their assertions stay the same.

- [ ] **Step 4: Run the tests, lint and type checks**

Run: `uv run pytest py -q && uv run ruff check . && uv run mypy py`

Expected: everything passes and the checks are clean. `generate.py` still uses the M1 behaviour at this point. Task 2 replaces it.

- [ ] **Step 5: Commit**

Commit message: `feat(sim): add the full config schema and account population`.

### Task 2: Normal behaviour, day buckets, balances and the streamed writer

**Files:**
- Create:
  - `py/rg_sim/src/rg_sim/behaviour.py` (normal flows for one day)
  - `py/rg_sim/src/rg_sim/world.py` (the day loop, buckets, balances and writer)
  - `py/rg_sim/tests/test_rg_sim_world.py`
- Modify:
  - `py/rg_sim/src/rg_sim/generate.py`, which shrinks to `generate(config, out_dir) -> manifest`, calls `world.build`, and keeps `PAYMENT_EVENT_COLUMNS`
  - `GROUND_TRUTH_COLUMNS`, which gains `gt_payment_type`

**Interfaces:**
- Consumes: `Population` (Task 1).
- Produces:
  - `normal_payments(day: int, pop: Population, rng, config) -> pl.DataFrame` with the columns `event_ms`, `payer`, `payee`, `amount_cents`, `payment_type` and `remit`.
  - `class DayBuckets` with `add(frame)` (routes rows to their day by `event_ms`) and `pop(day) -> pl.DataFrame`.
  - `build(config, out_dir) -> dict` (the manifest). It writes `accounts.parquet` and `payments.parquet`; `labels.parquet` arrives in Task 5.
  - The `payments.parquet` columns are `PAYMENT_EVENT_COLUMNS + ["gt_is_fraud", "gt_fraud_type", "gt_scenario_id", "gt_payment_type"]`, sorted by `(created_at, uetr)`.

- [ ] **Step 1: Write the failing tests**

Use a 300-retail, 40-business, 3-new-per-day, 10-day config:

- `test_outgoing_rate_matches_config_mean`: retail outgoing payments per open account per day are within 10% of the mean, and the same holds for business.
- `test_salary_paid_on_business_days_by_the_employer`: every `SALARY` payment goes from the account's employer to the account, on a weekday.
- `test_bills_land_near_their_monthly_day`: rent lands on days 1–3 of the month, utilities on 13–17 and phone on 18–22, in local time.
- `test_no_payment_before_either_party_opens`
- `test_balances_never_negative`: a recomputation from `opening_balance` and the daily nets stays at or above 0. `world.build` exposes these for tests through `return_balances=True`.
- `test_new_payee_rate_close_to_config`: first-time pairs per account-month are within 25% of `new_payee_rate_per_month`.
- The M1 `test_rg_sim_generate.py` tests (determinism, schema, sort, UETRs, amounts, window and manifest) must still pass against the new generator.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_sim -q -k "world or generate"`

Expected: the new tests fail.

- [ ] **Step 3: Implement it, keeping memory bounded (D7)**

Draw the weekly curve from fixed weights in code:
- Purchases: Monday–Friday 1.0, Saturday 1.4, Sunday 1.2.
- Bills and payroll: weekdays only. A due date that falls on a weekend moves to the Friday before.

- [ ] **Step 4: Run the tests, then time the dev world**

Run: `uv run pytest py -q`

Expected: every test passes.

Then run `time uv run rg-sim generate --config sim/configs/dev.yaml --out data/runs/dev` and record the payment count and wall time in the ledger.

- [ ] **Step 5: Commit**

Commit message: `feat(sim): add retail and business behaviour with day buckets and balances`.

### Task 3: Mule rings, ATO and APP scam injectors

**Files:**
- Create:
  - `py/rg_sim/src/rg_sim/injectors/{__init__.py,mule.py,ato.py,app_scam.py}`
  - `py/rg_sim/tests/test_rg_sim_injectors.py`
- Modify: `world.py`, which calls the injectors each day and pushes their chains into `DayBuckets`

**Interfaces:**
- Consumes: `Population`, today's start-of-day balances, and `DayBuckets` (Task 2).
- Produces:
  - `build_rings(pop, rng, config) -> list[Ring]`, where `Ring` holds `ring_id`, `members`, `entry` and `cash_out`, and `members_open_by(day)` returns the members usable that day.
  - `forward_chain(ring, start_ms, amount_cents, rng, *, structuring: bool, threshold_cents: int) -> pl.DataFrame`, a hop chain labelled `MULE` or `STRUCTURING`.
  - `ato_incidents(day, pop, balances, rings, rng, config) -> pl.DataFrame` and `app_incidents(...)`, each returning the incident payments plus their forward chains, with `gt_*` set.
  - Each module's docstring describes the real-world pattern from §3.5 and §7.5.
  - `accounts.parquet` gets its §7.4 ground-truth flags here: `is_mule`, `mule_ring_id`, and `compromised_at` (UTC milliseconds of the first ATO compromise, or null).

- [ ] **Step 1: Write the failing tests**

Use fixed seeds and small hand-built populations:

- `test_accounts_ground_truth_flags_match_injected_incidents`: every ring member has `is_mule` and its `mule_ring_id`, and every ATO victim's `compromised_at` equals its incident's start.

- `test_ring_sizes_and_cash_out_institution_differs`
- `test_ring_members_used_only_after_open_day`
- `test_forward_chain_keeps_80_to_98_percent_per_hop_within_5_to_90_minutes`
- `test_ato_drains_50_to_95_percent_to_unpaid_ring_entries`: 1 to 6 payments, inside 2 to 48 hours.
- `test_ato_on_zero_balance_makes_no_payment` (Review Focus 5).
- `test_app_payments_are_3_to_20x_median_daytime_with_templates`
- `test_every_injected_amount_is_at_least_one_cent`
- `test_incident_ids_link_each_chain`: all of a chain's payments share one `gt_scenario_id`.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_sim -q -k injectors`

Expected: errors.

- [ ] **Step 3: Implement the injectors and wire them into `world.build`**

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest py -q`

Expected: every test passes.

- [ ] **Step 5: Commit**

Commit message: `feat(sim): add mule ring, account takeover and app scam injectors`.

### Task 4: Structuring drift

**Files:**
- Create: `py/rg_sim/src/rg_sim/injectors/structuring.py`
- Modify:
  - `world.py`, routing proceeds to structuring rings once `sim_day >= drift.start_day`
  - `test_rg_sim_injectors.py`

**Interfaces:**
- Produces `recruit_structuring_rings(pop, rings, rng, config) -> list[Ring]`, which chooses the institution with the fewest mule members. Proceeds use the threshold from R001's `amount_cents` condition in `rules.v1.yaml`, read through `rg_common.rules` (Task 9). Until Task 9 lands, a single constant `R001_AMOUNT_CENTS = 500_000` carries a `TODO(PROGRESS Open)`, removed in Task 9.

- [ ] **Step 1: Write the failing tests**

- `test_no_structuring_before_start_day`
- `test_structuring_pieces_are_90_to_99_percent_of_threshold`: every piece is in $4,500–$4,950, strictly under $5,000.
- `test_structuring_uses_the_least_mule_heavy_institution`
- `test_structuring_chains_have_3_to_6_hops`
- `test_every_label_uetr_exists_and_no_payment_outside_window` (Review Focus 4): run a 12-day world with `drift.start_day = 6`.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_sim -q -k structuring`

Expected: the new tests fail.

- [ ] **Step 3: Implement it**

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest py -q`

Expected: every test passes.

- [ ] **Step 5: Commit**

Commit message: `feat(sim): add structuring drift scenario`.

### Task 5: Labels, the `label.v1` contract and label replay

**Files:**
- Create:
  - `py/rg_sim/src/rg_sim/labels.py`
  - `contracts/schemas/label.v1.schema.json`
  - `contracts/samples/json/label/{valid,invalid}-NN.json`
- Modify:
  - `py/rg_common/src/rg_common/models.py`, adding `Label`
  - `test_rg_common_contracts.py`, adding `label` to `MODELS`
  - `world.py`, writing `labels.parquet`
  - `replay.py`, merging payments and labels in event-time order and sending labels to `payments.labels.v1`, keyed by UETR, with timestamp `labelled_at` and the same headers
  - `test_rg_sim_replay.py`

**Interfaces:**
- Produces:
  - `draw_labels(fraud_payments: pl.DataFrame, rng, config) -> pl.DataFrame` with the columns `uetr`, `is_fraud` (always true), `fraud_type`, `labelled_at` (UTC milliseconds) and `source`.
  - `Label`: a pydantic model matching `label.v1` (`additionalProperties: false`, `is_fraud: const true`).
  - `replay(...)` returns `labels_produced` alongside `produced`. `--rate` paces payments and labels together; labels are under 1% of events.

- [ ] **Step 1: Write the failing tests**

- `test_report_share_close_to_config_on_many_draws`: 20,000 synthetic fraud rows per type, each reported share within 2 points of `report_prob`.
- `test_delay_median_close_to_config_and_capped`: medians within 10%, and every delay at most `report_delay_days_max`.
- `test_sources_by_type`
- `test_label_samples_against_schema_and_model`: covered by the existing contracts test once `label` is added.
- `test_replay_merges_labels_in_event_time_order`: a pure `event_stream(run, from_day, to_day)` returns payment and label events sorted by `(time, uetr)`.
- `test_labels_outside_requested_days_not_sent`

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py -q -k "label or replay"`

Expected: the new tests fail.

- [ ] **Step 3: Implement it**

- [ ] **Step 4: Run the full suite and lint**

Run: `uv run pytest py -q && uv run ruff check . && uv run mypy py`

Expected: everything passes and the checks are clean.

- [ ] **Step 5: Commit**

Commit message: `feat(sim): add delayed fraud labels, label.v1 contract and label replay`.

### Task 6: Manifest, determinism and timing the full world

**Files:**
- Modify: `world.py` (manifest fields) and `test_rg_sim_generate.py`

**Interfaces:**
- The manifest gains:
  - `counts.labels` and `counts.accounts_by_type`
  - `fraud.incidents_by_type`, `fraud.payments_by_type` and `fraud.reported_share_by_type` (from ground truth)
  - `mule_rings` (count and sizes)
  - `files` (including `labels.parquet`)
  - `generation_seconds`

  `generation_seconds` is excluded from the determinism comparison and stored under `timing` so the file-hash check ignores it. `manifest.json`'s own hash isn't part of `files`.

- [ ] **Step 1: Write the failing tests**

- `test_same_seed_gives_identical_files_including_labels`
- `test_different_seed_gives_different_payments`
- `test_manifest_fraud_counts_match_payments_and_labels`

- [ ] **Step 2: Run the tests to confirm they fail, then implement and run them to confirm they pass**

Run: `uv run pytest py/rg_sim -q -k "manifest or seed"`

- [ ] **Step 3: Generate `full.yaml` and record the time (acceptance)**

Run: `/usr/bin/time -l uv run rg-sim generate --config sim/configs/full.yaml --out data/runs/full`

Record the wall time, peak memory (maximum resident set size), payment count and fraud counts in the ledger. If it takes more than 10 minutes, stop and report the real number (§2.4).

- [ ] **Step 4: Commit**

Commit message: `feat(sim): extend the manifest and pin determinism with labels`.

### Task 7: Data report (`rg-sim report`)

**Files:**
- Create:
  - `py/rg_sim/src/rg_sim/report.py`
  - `py/rg_sim/src/rg_sim/templates/report.html.j2`
  - `py/rg_sim/tests/test_rg_sim_report.py`
- Modify:
  - `cli.py`, adding `report --run [--strict] [--open]`
  - `py/rg_sim/pyproject.toml`, adding matplotlib and jinja2 at their ADR-001 versions

**Interfaces:**
- Produces:
  - `build_report(run_dir: Path, config: SimConfig) -> dict` with `stats` and `checks: list[{name, configured, observed, within_20pct: bool}]`.
  - `render(report: dict, out: Path) -> None`, which writes a self-contained `report.html` (PNG charts embedded as base64) and `report.json`.
  - The page title and banner read "Synthetic data".
- The checks compare observed against expected values:
  - ATO incidents against `Σ_accounts (open months) × ato_monthly_prob`
  - APP incidents the same way, over retail accounts
  - the ring count, which must match exactly
  - the reported share per type against `report_prob`
  - the median label delay per type
- Charts (§7.9): volumes by day and by hour, amounts by payment type, fraud counts and rates by type, the label delay distribution, reported versus unreported, mule ring sizes, and the main amount and count shifts before and after `drift.start_day`.

- [ ] **Step 1: Write the failing tests**

- `test_report_checks_pass_on_a_world_built_to_hit_the_rates`: a 6-month, 20,000-account world with fraud probabilities raised tenfold, so every check is statistically comfortable.
- `test_report_flags_a_rate_off_by_more_than_20pct`: build a report on a world whose labels were thinned on purpose.
- `test_report_html_says_synthetic_data_and_embeds_all_charts`

- [ ] **Step 2: Run the tests to confirm they fail, then implement and run them to confirm they pass**

Run: `uv run pytest py/rg_sim -q -k report`

- [ ] **Step 3: Run the acceptance check on the full world**

Run: `uv run rg-sim report --run data/runs/full --strict`

Expected: exit 0, with every check within 20% (§14 M2 acceptance). If any check fails, report the real numbers and stop.

- [ ] **Step 4: Commit**

Commit message: `feat(sim): add the synthetic data report with configured-vs-observed checks`.

### Task 8: Feature spec v1 and the reference features

**Files:**
- Create:
  - `contracts/features/features.v1.yaml`
  - `py/rg_common/src/rg_common/features.py` (the spec loader)
  - `py/rg_features/src/rg_features/reference.py`
  - `py/rg_features/tests/test_rg_features_reference.py`
  - `py/rg_features/tests/oracle.py` (the brute-force definitions)
- Modify: `py/rg_features/pyproject.toml`, adding `rg-common`, polars and the dev dependency hypothesis

**Interfaces:**
- Produces:
  - `load_feature_spec(version: str = "v1") -> FeatureSpec`, with `names: list[str]` (in index order), `remit_keywords: frozenset[str]`, `timezone: str` and `features: list[FeatureDef]`.
  - `reference_features(payments: pl.DataFrame) -> pl.DataFrame`. The input has the payment-event columns and `event_ms`, sorted by `(created_at, uetr)`. The output is `uetr` plus the 25 feature columns as float64, in input order.
  - `FeatureState`: per-account deques and dictionaries. It's reusable later for online-reference fixtures.
- `features.v1.yaml` fields per feature (§8.1): `name`, `index`, `dtype: float64`, `entity`, `window`, `definition`, `missing_value` (−1 or null), and `expected_direction`.
  - Top-level fields: `version: v1`, `timezone: America/Toronto`, `order: "(event_time_ms, uetr) ascending; windows exclude the current payment"`, and `remit_keywords: [INVESTMENT, SAFE, URGENT, CRYPTO, BITCOIN, PRIZE, LOTTERY, REFUND]`.
  - Definitions follow §8.1 plus D5. Windows: 1h is 3,600,000 ms, 24h is 86,400,000 ms and 90d is 7,776,000,000 ms.
  - The caps are: seconds-since features 30 days (2,592,000 s), except `pair_secs_since_last` at 90 days; ages at 365 days; `dbt_in_out_ratio_24h` at 10.
  - Feature 11 counts distinct creditors among the debtor's window payments whose own `dbt_new_payee` was 1.
  - Feature 17 is `in_24h_cents / (out_24h_cents + amount_cents)`, capped at 10.
  - Expected directions:
    - `up`: features 0, 1, 3–12, 15, 17–20 and 22
    - `down`: 13, 14, 16, 21 and 23
    - `none`: 2 and 24

- [ ] **Step 1: Write the failing tests**

- `test_spec_has_25_features_in_index_order`, plus a check that `names` matches the §8.1 table exactly.
- `test_reference_matches_oracle_on_random_streams`: a hypothesis test with up to 60 payments, 6 accounts and timestamps drawn from a set of 10 values, so equal timestamps are common (Review Focus 1). Integer features must be equal, and float features must match within 1e-12 relative.
- Each of these pins exact values on a hand-built stream:
  - `test_window_excludes_current_and_respects_uetr_tiebreak`
  - `test_first_seen_as_creditor_starts_the_age_clock` (Review Focus 3)
  - `test_amount_ratio_median_needs_three_and_uses_last_50`
  - `test_dst_spring_forward_hours` (Review Focus 2): 2027-03-14T06:59:59.999Z gives hour 1, and 07:00:00.000Z gives hour 3.
  - `test_caps_and_sentinels`
  - `test_remit_keyword_whole_tokens_only`: "SAFE ACCOUNT TRANSFER" gives 1, and "SAFEWAY" gives 0.
- `test_reference_speed_on_dev_day`: a 10,000-payment slice runs in under 10 s, as a guard against accidentally quadratic code.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_features -q`

Expected: errors.

- [ ] **Step 3: Implement it**

Write the oracle as one obvious O(n²) function per feature, read straight from the spec sentences. The reference uses incremental state.

- [ ] **Step 4: Run the tests, lint and type checks**

Run: `uv run pytest py -q && uv run ruff check . && uv run mypy py`

Expected: everything passes and the checks are clean.

- [ ] **Step 5: Commit**

Commit message: `feat(features): add feature spec v1 and the reference implementation`.

### Task 9: Shared rule grammar (Python and Java), and R005 in RULES_ONLY mode

This task needs Docker running (`colima start`) for the Java Testcontainers suite.

**Files:**
- Modify:
  - `contracts/rules/rules.v1.yaml` (the D4 grammar)
  - `java/scorer/src/main/java/com/railguard/scorer/rules/{Rule.java,RuleSet.java}`
  - `DecisionProcessor.java`
  - `RuleSetTest.java`
  - `world.py` (replace the `R001_AMOUNT_CENTS` constant with the rules file)
- Create:
  - `py/rg_common/src/rg_common/rules.py`
  - `py/rg_common/tests/test_rg_common_rules.py`
  - `contracts/samples/rules_cases.jsonl`, the shared parity table: `{"amount_cents", "mode", "features": {...} | null, "fired": [...]}`
  - `java/.../rules/{Condition.java,RuleInputs.java}`

**Interfaces:**
- Python:
  - `Rule(id, role, outcome, code, when)`
  - `load_rules() -> list[Rule]`
  - `evaluate(rules, *, amount_cents: int, mode: str, features: Mapping[str, float] | None) -> list[Rule]`
  - `fraud_rules(rules)`, `role == "fraud"`
- Java:
  - `record RuleInputs(long amountCents, Decision.Mode mode, Map<String, Double> features /* null until M4 */)`
  - `RuleSet.evaluate(RuleInputs)`
  - `sealed interface Condition`
  - `DecisionProcessor` passes `new RuleInputs(e.amountCents(), RULES_ONLY, null)`
- In both languages, a condition whose input isn't available (a feature, or the share, without features) makes its rule not fire. A file with an unknown input, an unknown comparator, or no comparator or two of them fails to load.

- [ ] **Step 1: Write the failing tests in both languages**

- Python and Java each run `rules_cases.jsonl`: R004 with inflow 0 doesn't fire, the −1 sentinel doesn't fire R004, R005 fires only in RULES_ONLY, and with features null only R000 and R005 can fire.
- Malformed rule files (two comparators, unknown input) are rejected.
- Java `RuleSetTest` keeps its strictness tests, adapted to the new grammar.
- `ScorerTopologyTest.largePaymentIsHeldByR000` still holds. A new test, `rulesOnlyModeHoldsFromThreeThousandDollars` (R005), uses `valid-01.xml` at $1,250 (ALLOW) and a $3,000 variant (HOLD with R005 and `FAIL_SAFE_REVIEW`).

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_common -q -k rules` and `cd java && ./gradlew :scorer:test --tests '*Rule*' --tests '*ScorerTopologyTest*'`

Expected: failures.

- [ ] **Step 3: Implement both languages and the new rules file in one commit**

The Java scorer loads `rules.v1.yaml` strictly at startup, so the file and the Java change must land together.

- [ ] **Step 4: Run the full suite**

Run: `make check test`

Expected: everything passes.

- [ ] **Step 5: Commit**

Commit message: `feat(rules): add the shared rule grammar with r001-r005 in python and java`.

### Task 10: Matured labels, the rules-only baseline, the honesty numbers and the `gt_` isolation test

**Files:**
- Create:
  - `py/rg_train/src/rg_train/{labels.py,baseline.py,honesty.py,cli.py}`
  - `py/rg_train/tests/test_rg_train_baseline.py`
  - `py/rg_common/tests/test_rg_common_gt_isolation.py`
- Modify: `py/rg_train/pyproject.toml`, adding `rg-common`, `rg-features`, polars, typer and the script `rg-train = "rg_train.cli:app"`

**Interfaces:**
- Produces:
  - `matured(payments: pl.DataFrame, labels: pl.DataFrame, start_ms: int, as_of_day: int, maturity_days: int = 30) -> pl.DataFrame` with `uetr` and `is_fraud: bool`, for matured payments only (D6).
  - `rules_only_baseline(run_dir, as_of_day) -> dict`. It computes reference features for every payment up to the as-of time, evaluates the `fraud` rules, and reports these on matured payments: `n_matured`, `n_fraud_known`, `hold_rate`, `precision`, `recall`, `value_detection_rate` and `fired_by_rule`.
  - `honesty.ground_truth_summary(run_dir, uetrs_held) -> dict`. This is the only `rg_train` module allowed to read `gt_` columns. It returns the unreported share by type and recall against ground truth.
  - CLI: `rg-train baseline --run <dir> --as-of-day N` prints JSON with `baseline` and `honesty` sections. The honesty section is labelled "ground truth: information a real bank would not have".
- `baseline.py` selects only the payment-event columns from `payments.parquet`, by name.

- [ ] **Step 1: Write the failing tests**

- `test_maturity_boundary_exactly_30_days`: a payment exactly 30 days before T is matured, and one 30 days minus 1 ms isn't.
- `test_label_after_as_of_counts_as_legit`
- `test_baseline_metrics_on_a_hand_built_world`: 6 payments, 2 frauds, and rules firing on known rows give exact precision, recall and value detection.
- `test_gt_columns_only_in_allowed_modules` (G8): scan every `.py` file under `py/` for `gt_`. Allowed places are `py/rg_sim/**`, `py/rg_train/src/rg_train/honesty.py`, `py/rg_train/tests/**` and the isolation test itself. Fail with the offending file and line.
- `test_baseline_never_reads_gt_columns`: run the baseline on a world whose `gt_` columns have been dropped from `payments.parquet`. It must still work.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py -q -k "baseline or maturity or gt_"`

Expected: errors.

- [ ] **Step 3: Implement it**

- [ ] **Step 4: Run the full suite, then the baseline on the dev world**

Run: `uv run pytest py -q`, then `uv run rg-train baseline --run data/runs/dev --as-of-day 60`

Record the printed metrics exactly in the ledger.

- [ ] **Step 5: Commit**

Commit message: `feat(train): add matured labels, rules-only baseline and gt_ isolation test`.

### Task 11: demo-m2, earlier demos, ADR-006, PROGRESS and the clean-clone run

This task needs Docker running.

**Files:**
- Create:
  - `scripts/demo-m2.sh`
  - `docs/adr/006-synthetic-data-only.md`
- Modify:
  - `Makefile`, adding `demo-m2` and `report`
  - `scripts/demo-m1.sh`, which now replays `--to-day 2`, since dev is 30 days
  - `PROGRESS.md`, `README.md`, and the ADR-001 "first used" column (matplotlib, jinja2)

- [ ] **Step 1: Write `scripts/demo-m2.sh`**

The demo:
1. Generates the dev world.
2. Runs `rg-sim report --run … --open`, printing every check line.
3. Runs `rg-train baseline --as-of-day 60` and prints the baseline and honesty sections.
4. Replays days 1–2 (payments and labels) at `--speed max`.
5. Collects, and asserts that decisions equal payments for those days and that `labels_produced` is above 0.

It exits 1 on any failure.

- [ ] **Step 2: Run every demo and the end-to-end test**

Run: `make demo-m2`, then `make demo-m1` and `make e2e`

Expected: all three pass. `demo-m1` and `e2e` still work after the world change, and HOLDs now include R005 (D4).

- [ ] **Step 3: Write ADR-006**

Cover synthetic data only (§1.2 and §2.6), why, the fictional identifiers, the "Synthetic data" labelling everywhere, and D1–D3 as the behaviour model and its limits.

- [ ] **Step 4: Run the clean clone, update PROGRESS and commit**

Run `make reset`, then clone into a fresh folder under `$HOME` and run `make bootstrap up demo-m2`. Paste the output into PROGRESS.

Record the full-world generation time, the report checks, the baseline metrics and the honesty numbers. Remove "minimal simulator" and "RULES_ONLY without R005" from "Stubs in place"; R000 stays (M4).

- [ ] **Step 5: Push and open a PR only when Anirud asks, then merge locally with `--no-ff`**

---

## Self-review notes

- **Coverage of spec §14 M2:**
  - full behaviours: Tasks 1 and 2
  - the fraud injectors: Tasks 3 and 4
  - labels and delays: Task 5
  - the drift config: Task 4
  - determinism and the manifest: Task 6
  - the data report: Task 7
  - the reference features: Task 8
  - the rules-only baseline on matured labels: Tasks 9 and 10
  - the `gt_` isolation test: Task 10
  - ADR-006 and the demo: Task 11
- **Acceptance:** the determinism test is Task 6, the 20% check on the full world is Task 7 Step 3, and the full-world generation time is Task 6 Step 3.
- **Roadmap gaps:** G7 (the rule grammar and R004's share) is Task 9, G8 (the `gt_` allowlist) is Task 10, and G9 (Parquet only, vectorised, timed) is Tasks 2 and 6.
- **Left for later on purpose:**
  - polars offline features and their parity test (M3)
  - the ranges for the DATA-001 null and sentinel rates, added to `features.v1.yaml` before the M4 freeze once real distributions exist (logged under Open)
  - Java feature conditions (M4)
- **Dependency order:** Task 4 uses R001's threshold, which comes from the rules file. Until Task 9 lands, the constant is marked with a `TODO` pointing to PROGRESS Open, and Task 9 removes it.
