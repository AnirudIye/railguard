Railguard: experience points
Resume facts for the Railguard fraud scorer and model validation workbench, from the experience bank (M9, 21 Dec 2026). Use only what is written here.

Project
Railguard: real-time payment fraud scorer and model validation workbench (Nov 2026 – Dec 2026, solo project)

Experience points
* Built a simulated real-time fraud scorer for synthetic ISO 20022 (pacs.008) Canadian instant payments as the first line, and a model validation workbench, modelled on OSFI E-23's expectations, as the second line that must approve every model before the scorer loads it
* Source in a private GitHub repository (private as of 21 Dec 2026); first commit 30 Nov 2026; 253 commits and about 7,200 lines of Java and 19,100 lines of Python at commit 01eb125 (21 Dec 2026)
* Stack: Java 21, Spring Boot 4.2, Kafka Streams on Kafka 4.4 (exactly-once), ONNX Runtime 1.32, Python 3.12, polars, scikit-learn HistGradientBoosting, skl2onnx, SHAP, FastAPI, SQLAlchemy and Alembic, PostgreSQL 17, SeaweedFS (S3), Prometheus, Grafana, Docker Compose, kind with a Helm 3 chart, GitHub Actions; 747 Python and 224 Java tests; runs on one laptop at $0 cost
* Scorer: 1,000 payments/s sustained for 10 min with p99 end-to-end latency of 341 ms (median of three runs; the 100 ms target was missed) on one Apple M5 Pro laptop (Colima, 8 CPUs, 10 GiB; commit 97cb5df); in-service p99 0.085 ms; zero lost or duplicate decisions under load and after a forced restart (SIGKILL mid-replay), and across a scorer rolling update on a local kind cluster
* Model: on out-of-time synthetic test data, PR-AUC of 0.440 (95% interval 0.319 to 0.487) against 0.0005 for the rules-only baseline
* Workbench: 22 automated validation tests across data, performance, calibration, stability, robustness, explainability and parity (21 run on this model; the fairness test doesn't apply to synthetic data without protected attributes); independent-approval gate; append-only audit log
* Drift loop: detected an injected structuring pattern 9 sim-days after it began and promoted a retrained challenger through validation and shadow mode 9 sim-days later; recall on the pattern went from 0.154 to 0.970 (ground truth on synthetic data; early recall on reported labels went from 0.133 to 0.987)

Rules for whoever writes the resume
* Never claim: real bank data, production use, E-23 compliance, or fraud caught in the real world. All data is synthetic.
* Latency numbers are from one laptop under the stated load profile.
* The end-to-end p99 target of 100 ms was missed (341 ms at 1,000/s); the step test found no throughput knee, so there is no maximum-throughput claim. Single-partition feature parity is exact; on 6 partitions 0.022% of payments had a feature off.
* The model has learned this simulator: 893 of the 948 true fraud payments in the test days were mule-ring hops. Reason codes agreed with SHAP's top 3 features 12.8% of the time against a 60% target.
* Don't link the repository while it is private.
