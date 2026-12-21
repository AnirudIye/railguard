# ADR-006: Synthetic data only

Status: accepted, 1 Dec 2026 (M2)

Note, 21 Dec 2026: this decision still holds for payments and fraud. M10's batch credit model uses Freddie Mac's public loan data instead: [ADR-016](016-credit-default-model.md).

## Context

Railguard scores payments for fraud and validates the model that does it. Both halves need payments, accounts and fraud labels. Real bank data is out of scope (spec §1.2): there is no bank to get it from, it would carry customers' personal information, and a portfolio project can't hold it safely. Public fraud datasets don't fit either. They are card transactions or anonymised feature columns, not account-to-account instant payments with payees, institutions and remittance text, and none of them have the delayed, incomplete labels this project is about.

The spec's honesty rules (§2.6) also require every output to say the data is synthetic, so nobody reads a Railguard number as a measured result on real customers.

## Decision

- **All data comes from `rg_sim`.** A seeded generator builds the world (accounts, payments, fraud, labels) from a YAML config. The same config and seed give byte-identical Parquet files, and the manifest records the config hash, the seed and the file hashes.
- **Identifiers are fictional by construction.** Account numbers look like `CA-905-000000012345`, institutions are the fictional numbers 901 to 915 (`SIM BANK 901` and so on, spec §6.3), and names are `SIM PERSON n` and `SIM MERCHANT n`. Message IDs start with `RGSIM-`.
- **"Synthetic" appears wherever data is shown.** That covers the README, the help text of `rg-sim` and `rg-train`, the first line the demo scripts print, the data report's title and the Grafana dashboard.
- **Ground truth stays with the simulator.** `payments.parquet` carries `gt_` columns (true fraud flag, type, incident ID, payment type) so the report can measure what the labels miss. Only `rg_sim`, `rg_train.honesty` and tests may mention them, and a test fails the build if any other Python module does. The scorer never sees them, because it receives pacs.008 XML, which has no such fields.
- **The behaviour model** (plan decisions D1 to D3):
  - Retail accounts are paid by an employer, pay bills on schedules, and make person-to-person payments and purchases. Business accounts pay payroll and suppliers.
  - Amounts are lognormal for each account and payment type. Timing follows a Toronto-local daily curve and a weekly curve.
  - Fraud comes from four injectors: account takeover, APP scams, mule rings that pass proceeds hop by hop, and structuring under the R001 amount from the drift start day. A takeover drains at most `fraud.ato_max_drain_cents` ($50,000 in every config), and no mule or structuring hop sends on more than it received.
  - A fraud payment is reported with a probability for its type, after a lognormal delay. Some fraud is never reported.

## Limits

These limits are deliberate, and any result from this data carries them:

- The world is simpler than reality. It has no salaries that change, no account closures, no seasonal spending, no refunds or reversals, and no customer who is both retail and business.
- Fraud follows the patterns the injectors encode. A model that learns them has learned this simulator, not fraud in general. Recall on a new real-world pattern is unknown.
- The fraud rates, report probabilities and delays come from the config, not from a measured source. The dev world multiplies the fraud probabilities by 10 so a 30-day world has enough cases to test with.
- Balances are approximate: they update at each day's close, not at each payment. Business balances also grow without limit, because businesses take in more than they pay out. The drain cap keeps those balances out of the fraud amounts.
- Labels never come back as false positives. Every label is true fraud, while real investigations sometimes clear a reported payment.

## Alternatives considered

- **A public fraud dataset** (for example the Kaggle credit-card set or PaySim). Card or mobile-money transactions don't have the payee, institution and remittance fields that pacs.008 carries, so the feature spec couldn't be built on them, and they come with labels that are complete and immediate.
- **A third-party synthetic-data generator.** It would be one more dependency, and the injectors are the part a reviewer needs to read. Writing them as small modules with docstrings keeps the fraud model in plain view.

## Consequences

- Every metric in the README and reports is a result on this simulator, and says so.
- Changing the world (a new injector, a stronger drift) means changing the config or `rg_sim`, then regenerating. Old runs stay reproducible from their manifest.
- The project can be shared publicly without any data agreement.
