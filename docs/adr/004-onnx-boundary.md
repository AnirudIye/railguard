# ADR-004: ONNX is the boundary between training and scoring

Status: accepted, 2 Dec 2026 (M3)

## Context

The model is trained in Python (scikit-learn) and scored in Java (the Kafka Streams scorer, M4). Something has to carry the trained model across that line without retraining or reimplementing it, and the scorer has to be able to prove it computes the same scores as training did. Spec §8.8 names ONNX and the PAR-001 parity test.

## Decision

- **Format.** `rg_train.export.export_onnx` converts the champion with `skl2onnx.convert_sklearn`: one input named `features`, `FloatTensorType([None, 25])`, ZipMap off so probabilities come out as a plain tensor, and target opset 22 (`TARGET_OPSET`, the highest skl2onnx 1.20.0 supports; ADR-001). The opset goes into `model_meta.json` as `onnx_opset`.
- **float32 at the boundary.** Features are computed in float64 and cast to float32 once, in `Dataset.matrix`. Training, the ONNX parity check and the golden vectors all use that one float32 matrix, so they all see the same numbers.
- **PAR-001.** onnxruntime's fraud probability is compared with `predict_proba` on the whole float32 test split. If the largest absolute difference is above 1e-5, `rg-train run` raises before anything is written, and no `artifacts/v<N>/` folder appears. The measured difference is stored as `onnx_parity_max_abs_diff`.
- **Golden vectors.** `model_meta.json` carries 100 test rows: the 50 highest raw scores and 50 seeded others, each with its UETR, its float32 features written as JSON numbers, and the expected raw and calibrated scores. A float32 written as a JSON double reads back bit for bit, and a test checks that. The scorer (M4) runs them at startup.
- **Integrity.** `onnx_sha256` in `model_meta.json` is the hash the registry and the scorer's gate check (M5, M6).
- **protobuf pin.** skl2onnx 1.20.0 writes bools into int attributes for HistGradientBoosting, which protobuf 7 rejects, so protobuf stays at 6.33.6 until skl2onnx fixes it (ADR-001).

## Alternatives considered

- **Pickle or joblib.** Python-only, unsafe to load from a registry, and gives Java nothing.
- **Reimplementing the trees in Java from a JSON dump.** It would work, but every model family change means new Java code, and parity would depend on our own tree walker.
- **PMML.** Weaker support for HistGradientBoosting and a slower Java runtime than onnxruntime.

## Consequences

- Python and Java load the same `model.onnx`, and the scorer can check itself against the golden vectors before it scores anything.
- Calibration stays outside the graph (ADR-005), so the scorer applies the isotonic table itself.
- A scikit-learn or skl2onnx upgrade has to keep PAR-001 green, or the model can't be exported.
