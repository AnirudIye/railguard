# ADR-012: Rules-only fail-safe when no approved model is available

Status: accepted, 8 Dec 2026 (M6)

## Context

The scorer may only score with a model the workbench approved and promoted (spec §4.3). Sometimes it has none:

- the inventory has no champion yet, as on a fresh stack or in `make e2e` and `make demo-m2`
- the validator retired the champion with no successor
- registry-api can't be reached when the scorer starts
- every champion the registry names fails the scorer's checks (status, sha256, metadata or the golden vectors, ADR-007)

Payments keep arriving either way, and an instant payment needs an answer in milliseconds, so stopping isn't an option. Letting everything through would remove the fraud control entirely. Holding everything would stop every payment the bank sends.

## Decision

With no champion loaded the scorer decides by rules only (spec §9.4):

- Each decision carries `mode: RULES_ONLY` and a null `score`, `model_name` and `model_version`.
- Rules R001 to R004 still fire, because the 25 features are computed whether or not a model is loaded.
- R005 (`contracts/rules/rules.v1.yaml`) holds every payment of $3,000 or more, with reason `FAIL_SAFE_REVIEW`. It fires only in rules-only mode.
- The gauge `railguard_rules_only` reads 1, so an operator can see the mode on a dashboard or alert on it.
- `scorer.model.require-model=true` makes the scorer refuse to start instead, for a deployment that would rather fail its readiness check than run without a model.

Getting into the mode and out of it:

- At startup the scorer asks registry-api for the champion up to 6 times, one try and 5 retries (spec §9.4 says "unreachable after 5 retries"). The waits between them double from 1 s: 1, 2, 4, 8 and 16 s, about 31 s in all plus any request timeouts. It then starts rules-only, or with the champion if an attempt got one.
- After that it syncs every 30 s and on every lifecycle event (ADR-007, plan D4). The first sync that loads an approved champion ends rules-only mode, with no restart.
- A 404 on the champion means there is none. A 503, any other 5xx, a timeout or a body that isn't JSON means registry-api is unavailable, and the scorer keeps whatever it has.

The M6 plan's Review Focus pins three cases, each with a test:

- Registry unavailable after startup (Review Focus 2): a scorer with a champion keeps it and its shadow while registry-api is stopped or answering errors, and never reads an error as "no champion". Test: `keepsTheChampionWhileTheRegistryIsDown` in `ModelSyncTest`.
- A refused new champion (Review Focus 3): tampered bytes, a status that isn't approved or a failed smoke test leave the current champion serving. The refusal logs one WARN and adds 1 to `railguard_model_refused_total{reason}` once per sync, and the scorer never drops to rules-only because of it. Test: `refusedChampionLeavesTheCurrentOneServing`.
- A refused new shadow empties the shadow slot instead. The inventory has already closed the deployment before it, so its scores would be recorded for a model nobody is comparing. Test: `refusedShadowEmptiesItsSlot`.
- Retiring the champion with no successor (Review Focus 5): within one sync the gauge reads 1, decisions say `RULES_ONLY` and R005 holds $3,000 or more. Test: `retiringTheChampionMeansRulesOnly`. Step 8 of `make demo-m6` reaches the same state another way: it stops registry-api, restarts the scorer and replays a sim-day.

## Alternatives considered

- If the scorer refused to start or stopped deciding, every payment would wait, or fail, until someone fixed the registry. That's available as `require-model=true` but isn't the default.
- If the scorer kept the last champion on disk and loaded it at startup, a champion the validator retired could come back after a restart, which is the bypass the approval gate exists to prevent.
- If it fell back to the previous champion automatically, it would serve a version nobody approved for this moment, and it may be the one retired for a reason.
- Allowing everything removes the control, and holding everything stops the payment system. R005 holds only the payments where a missed fraud would cost the most.

## Consequences

- In rules-only mode the hold rate rises, because R005 holds every payment of $3,000 or more on top of R001 to R004. In `make demo-m6` on 8 Dec 2026 the scorer held 13.7% of dev-world days 7 to 9 with the model and 19.9% of day 10 by rules only (3,721 of 18,718 payments). R005 held all 3,240 payments of $3,000 or more and fired on none below. The numbers come from synthetic data; the cost falls on reviewers' time, not on customers' money.
- A scorer started while registry-api is down takes about 31 s longer to start, and then serves rules-only until a sync succeeds. In the same run the 6 attempts spanned 31 s, the scorer decided by rules only 35 s after its restart, and it served the champion again 33 s after registry-api came back.
- After a promotion whose new champion the scorer refuses, a running scorer keeps serving the previous champion, although the same transaction moved it to RETIRED. A scorer restarted in that state finds no approved champion and decides by rules only.
- Each refused model is downloaded and counted again on every sync until the validator retires it or promotes another version.
- Rules-only decisions carry no score, so `rg-wb compare-shadow` against them can compare decisions and the challenger's scores, but not score PSI (plan ruling R4).
