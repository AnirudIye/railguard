Railguard: experience points
Resume facts for the Railguard fraud scorer and model validation workbench, from the experience bank (after the open items, 23 Dec 2026). Use only what is written here.

Project
Railguard: real-time fraud scorer for simulated payments, and a model validation workbench (Nov 2026 – Dec 2026, solo project)

Experience points
* Built a simulated real-time fraud scorer for synthetic ISO 20022 (pacs.008) Canadian instant payments as the first line, and a model validation workbench, modelled on OSFI E-23's expectations, as the second line that must approve every model before the scorer loads it
* Source in a private GitHub repository (private as of 23 Dec 2026); first commit 30 Nov 2026; 329 commits and about 8,600 lines of Java and 21,800 lines of Python at commit 2a795fd (23 Dec 2026)
* Stack: Java 21, Spring Boot 4.2, Kafka Streams on Kafka 4.4 (exactly-once), ONNX Runtime 1.32, Python 3.12, polars, scikit-learn HistGradientBoosting, skl2onnx, SHAP, FastAPI, SQLAlchemy and Alembic, PostgreSQL 17, SeaweedFS (S3), Prometheus, Grafana, Docker Compose, kind with a Helm 3 chart, GitHub Actions; 948 Python and 292 Java tests; runs on one laptop at $0 cost
* Scorer: 1,000 payments/s sustained for 10 min with p99 end-to-end latency of 75 ms (median of three runs, against a 100 ms target) on one Apple M5 Pro laptop (Colima, 8 CPUs, 10 GiB; profile steady-1000, commit 57d83b2), down from 341 ms before a redesign of how payments are put back in time order; a step test kept the p99 under 250 ms up to 3,250/s in two runs and 3,000/s in the third; in-service p99 0.2 ms; zero lost or duplicate decisions under load and after a forced restart (SIGKILL mid-replay), and across a scorer rolling update on a local kind cluster
* Model: on out-of-time synthetic test data, PR-AUC of 0.411 (95% interval 0.387 to 0.444) against 0.091 (0.019 to 0.170) for logistic regression and 0.0008 for the rules-only baseline
* Workbench: 22 automated validation tests across data, performance, calibration, stability, robustness, explainability and parity (21 run on this model; the fairness test doesn't apply to synthetic data without protected attributes); independent-approval gate; append-only audit log
* Drift loop: detected an injected structuring pattern 10 sim-days after it began and promoted a retrained challenger through validation and shadow mode 9 sim-days later; recall on the pattern went from 0.200 to 0.982 (ground truth on synthetic data; early recall on reported fraud of every type went from 0.172 to 0.985)

Rules for whoever writes the resume
* Never claim: real bank data, production use, E-23 compliance, or fraud caught in the real world. All payments are synthetic. The one real dataset, Freddie Mac's loan sample, trains a separate mortgage default model that never scores live and that failed validation, so don't quote results from it.
* Latency numbers are from one laptop under the stated load profile.
* The 100 ms target is for 1,000/s over 10 minutes. At 500/s the p99 was 107 ms, and at 250/s it was 135 to 147 ms. Single-partition feature parity is exact; on 6 partitions none of 50,000 payments had a feature off, in nine comparisons.
* The model has learned this simulator: 525 of the 561 true fraud payments in the test week were mule-ring transfers.
* Reason codes match SHAP's top 3 features for 98.9% of the codes given, but answering one code every time would score 99.45%. Quote the overlap of 88.1% instead.
* The simulated world was tuned so that the monitor would catch the new pattern, so the drift result shows that the loop works, not how fast it would notice a real change. The second model also learned from reported payments of the same two rings, so 0.982 doesn't say how it would do on new ones.
* Don't link the repository while it is private.
