# ADR-005: HistGradientBoosting, with calibration and thresholds outside ONNX

Status: accepted, 2 Dec 2026 (M3)

## Context

The champion has to rank rare fraud (well under 1% of payments) among millions of payments, train in minutes on a laptop, export to ONNX, and produce scores that mean something as probabilities, because the hold and block thresholds and the monitor (M7) read them that way. Spec §8.5 and §8.6 fix the model family, isotonic calibration and the threshold rules.

## Decision

- **Model.** `HistGradientBoostingClassifier` on the 25 numeric features, no `categorical_features`. Early stopping uses the validation split directly (`X_val=`, `y_val=`, `n_iter_no_change=20`), which scikit-learn 1.9.1 supports, so no training rows are held out a second time.
- **Search.** 30 random trials seeded with `np.random.default_rng(seed)` over learning rate (log 0.02–0.3), `max_leaf_nodes` (15–127), `min_samples_leaf` (log 20–1,000), L2 (log 1e-3–10), `max_iter` (200, 500 or 1,000) and class weighting (`"balanced"`, 1:10 or 1:100). Imbalance handling is part of the search because §8.5 says to choose it on validation PR-AUC. The best trial has the highest validation average precision on raw scores. `search.json` logs every trial.
- **Search sample.** One full-data trial on the full world took 103 s, over the 90-second budget, so each trial fits every fraud row plus a seeded 25% of legitimate training rows weighted by 4. The chosen parameters are then refitted on the whole training split. `hyperparameters.search_sample` records it.
- **Calibration as a table.** `IsotonicRegression(out_of_bounds="clip")` is fitted on validation raw scores and stored as `calibration.thresholds` and `calibration.values` in `model_meta.json`. `rg_train.calibration.calibrate` is `np.interp` over that table, clipped at both ends. That one function is what the Java scorer copies in M4, and a test holds it equal to `IsotonicRegression.predict`.
- **t_hold.** The lowest distinct calibrated validation score `s` with `mean(score >= s) <= 0.5%`. A payment is held when its score is `>= t_hold`. Isotonic regression makes plateaus, so the real validation hold rate can be lower than 0.5%; it's recorded as `valid_hold_rate`. If even the top plateau holds more than 0.5%, the threshold sits just above it and nothing is held.
- **t_block.** The lowest distinct `s` where the validation payments at or above it have precision of at least 0.9 and make up at most 0.1% of payments. If no score meets both, `t_block` is `null` and the model never blocks on its own; only rules can block (§8.6). The evaluation reports which case applies.
- **BLOCK beats HOLD.** A blocked payment isn't also counted as held. Value detection counts fraud dollars held or blocked.

## Alternatives considered

- **Calibration inside the ONNX graph** (for example `CalibratedClassifierCV`). It would tie calibration to skl2onnx's converter support, and the scorer couldn't recalibrate without a new graph. A table is a dozen lines in any language.
- **Platt scaling.** Assumes a sigmoid shape that a boosted model's scores don't follow. Isotonic makes no shape assumption, and there are enough validation rows to fit it.
- **XGBoost or LightGBM.** Faster on large data, but one more native dependency and its own ONNX converter. HistGradientBoosting is in scikit-learn, which the project already pins.

## Consequences

- Raw scores carry the ranking (PR-AUC, ROC-AUC); calibrated scores carry the decisions and the calibration metrics.
- The scorer needs `model.onnx`, the calibration table, `t_hold` and `t_block` from `model_meta.json`, and it applies them in that order.
- A plateau in the isotonic table can make two very different raw scores calibrate to the same value. That's expected, and the thresholds are written for it.
