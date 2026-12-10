# ADR-001: Monorepo with Python and Java side by side

Status: accepted, 30 Nov 2026 (M0)

## Context

Railguard has a Java scorer (the first line) and Python code for the simulator, training, the validation workbench, the registry API and the monitor. Both languages read the same contracts: JSON Schemas, the feature spec, the rule set and the pacs.008 golden samples. Parity tests compare Python and Java results on shared fixtures.

## Decision

- One repository. Python lives under `py/` as one uv workspace with a single `uv.lock`. Java lives under `java/` as a Gradle build with a version catalog. Shared contracts live under `contracts/`.
- One Makefile drives both toolchains, so `make bootstrap up demo-mN` works from a clean clone.
- Every version is pinned exactly. Versions were chosen at the start of M0 (30 Nov 2026) as the latest stable releases compatible with Python 3.12 and Java 21. They change only for a reason logged in `PROGRESS.md`.
- Each Python dependency is added to a package's `pyproject.toml` in the milestone that first uses it, at the version recorded here.

## Alternatives considered

- **One repository per language.** A contract change would need coordinated changes in two repositories, and parity fixtures would have to be copied between them.
- **A polyglot build tool such as Bazel or Pants.** One tool for both languages, but heavy to set up for a solo project, and not what the target bank teams use day to day.

## Consequences

- A single clone has everything needed for every milestone demo, and contract changes land in one commit.
- Two build tools (uv and Gradle) sit behind one Makefile.
- Test file names must be unique across Python packages, because mypy maps each test file to a top-level module name.
- Docker on this laptop runs in Colima, which shares only the home folder with its VM. A clone outside `$HOME` gets empty bind mounts, so compose's topic script and Grafana provisioning go missing.
- `GRADLE` in the Makefile defaults to `./gradlew` and can be overridden, for example to run the wrapper inside `eclipse-temurin:21-jdk` on a machine without a JDK.

## Pinned versions

### Python

Resolved from PyPI on 30 Nov 2026 with `uv pip compile --python-version 3.12`. The source for each entry is `https://pypi.org/project/<name>/<version>/`.

| Package | Version | First used |
| --- | --- | --- |
| Python | 3.12 (3.12.15 locally) | M0 |
| uv | 0.13.10 (0.13.0 locally, from Homebrew) | M0 |
| uv_build (build backend) | 0.13.10 | M0 |
| numpy | 2.5.5 | M0 |
| scikit-learn | 1.9.1 | M0 |
| joblib | 1.6.0 | M5 |
| skl2onnx | 1.20.0 | M0 |
| onnx | 1.23.2 | M0 |
| onnxruntime | 1.32.0 | M0 |
| protobuf | 6.33.6 (see the note below) | M0 |
| fastapi | 0.165.0 | M0 |
| uvicorn | 0.55.0 | M0 |
| httpx2 (dev only, used by Starlette's `TestClient`) | 2.17.0 | M0 |
| httpx | 0.29.0 | M5 |
| pytest | 9.2.0 | M0 |
| pytest-cov | 7.1.0 | M0 |
| hypothesis | 6.170.27 | M0 |
| mypy | 2.4.1 | M0 |
| ruff | 0.17.6 | M0 |
| polars | 2.2.0 | M1 |
| pydantic | 2.14.4 | M1 |
| pydantic-settings | 2.16.4 | M5 |
| typer | 0.29.3 | M1 |
| confluent-kafka | 2.16.2 | M1 |
| lxml | 6.2.1 | M1 |
| jsonschema | 4.26.0 | M1 |
| types-jsonschema (dev) | 4.26.0.20261006 | M1 |
| types-PyYAML (dev) | 6.0.12.20261122 | M1 |
| pyyaml | 6.0.4 | M1 |
| structlog | 26.1.0 | M1 |
| matplotlib | 3.11.2 | M2 |
| jinja2 | 3.1.6 | M2 |
| shap | 0.54.1 | M3 (reason reference importances) |
| sqlalchemy | 2.1.9 | M5 |
| psycopg (with psycopg-binary) | 3.3.9 | M5 |
| alembic | 1.20.1 | M5 |
| weasyprint (optional, PDF only) | 70.0 | M5 |
| testcontainers | 4.15.0 | M5 |
| boto3 | 1.44.18 | M5 |
| moto (dev only, S3 mock) | 5.2.6 | M5 |
| prometheus-client | 0.26.0 | M7 |
| hdrhistogram | 0.10.8 | M7 |

**M5's rows.** The M5 plan pins each new library at the release current when M5 started, on 4 Dec 2026. Two planned rows moved, pydantic-settings from 2.16.3 to 2.16.4 and boto3 from 1.44.15 to 1.44.18, and the moto row is new. No package had used pydantic-settings or boto3 before M5, so nothing earlier changed.

**M6 adds no versions.** registry-api now depends on `rg-common` and confluent-kafka, and `rg_wb` on confluent-kafka, all at the pins above. The registry-api image therefore also carries SQLAlchemy, psycopg, boto3, pydantic-settings, lxml and pyyaml at M5's and M1's versions. Its base image and uv are unchanged.

**WeasyPrint without its system libraries.** WeasyPrint needs pango, which this laptop doesn't have, and Homebrew is outside the allowed download sources (spec §2.4). `import weasyprint` raises `OSError` here, so `rg-wb validate` writes HTML reports only, as spec §16.1 allows, and renders a PDF on any machine where pango loads. Installing pango waits for Anirud's OK.

**The protobuf pin.** With protobuf 7.36.2, `skl2onnx.convert_sklearn` fails on `HistGradientBoostingClassifier` with `TypeError: Field onnx.AttributeProto.ints: Expected an int, got a boolean`. skl2onnx 1.20.0 writes Python `False` for leaf nodes in `nodes_missing_value_tracks_true`, and protobuf 7 rejects bools in int fields. protobuf 6.33.6, the newest 6.x that onnx 1.23.2 accepts, still converts them with a `DeprecationWarning`. pytest filters that one warning by its exact message. Lift the pin when a skl2onnx release fixes the converter.

**ONNX opset.** The target opset is 22, the highest that skl2onnx 1.20.0 supports (onnx 1.23.2 defines up to 28). onnxruntime 1.32.0 loads it. The Java onnxruntime should be the same version.

### Java

Looked up on 30 Nov 2026. Libraries come from each artifact's `maven-metadata.xml` on Maven Central. Gradle comes from `https://services.gradle.org/versions/current`. Versions marked "managed" come from the Spring Boot 4.2.0 BOM (`spring-boot-dependencies-4.2.0.pom`) and aren't pinned separately.

| Item | Version | First used |
| --- | --- | --- |
| Java | 21 (Eclipse Temurin) | M0 |
| Gradle wrapper | 9.9.3, with `distributionSha256Sum` 4f2135b741f272acc88c168a52202a0a63fceee0cd61ee753da79694cd2b1e4b | M0 |
| Spring Boot (plugin and BOM) | 4.2.0 | M0 |
| Spotless Gradle plugin | 8.12.0 | M0 |
| google-java-format | 2.0.0 | M0 |
| Error Prone (`error_prone_core`) | 2.53.0 | M0 |
| JUnit Jupiter | 6.1.3 (managed) | M0 |
| AssertJ | 3.27.7 (managed) | M0 |
| Micrometer | 1.18.0 (managed) | M0 |
| kafka-clients and kafka-streams | 4.4.0 (managed) | M1 |
| Jackson | 3.1.8 (managed) | M1 |
| Testcontainers | 2.0.5 (managed) | M1 |
| Awaitility | 4.3.0 (managed) | M1 |
| onnxruntime (CPU) | 1.32.0, the same as Python | M4 |
| `com.networknt:json-schema-validator` (test) | 3.0.9, built on Jackson 3 | M1 |
| `tools.jackson.dataformat:jackson-dataformat-yaml` | 3.1.8 (managed) | M1 |
| spring-kafka | Not used: Kafka Streams runs directly (Task 7 of the M1 plan) | — |

**Error Prone without its Gradle plugin.** The `net.ltgt.errorprone` plugin is published only to the Gradle Plugin Portal, not to Maven Central. Instead, `scorer/build.gradle.kts` passes the javac flags from errorprone.info/docs/installation directly: a forked compiler with the `--add-exports` and `--add-opens` flags, `-Xplugin:ErrorProne`, `-XDcompilePolicy=simple`, `--should-stop=ifError=FLOW` and `-XDaddTypeAnnotationsToSymbol=true` (needed on JDK 21). `error_prone_core` goes on the annotation processor path. To check the wiring, a class containing `new Exception();` was compiled, and the build failed with `[DeadException] Exception created but not thrown`. Everything Gradle needs resolves from Maven Central.

**Images.** The scorer runs on `eclipse-temurin:21-jre@sha256:d77e090ae1f6970c047b443c6f0a6c1358b0426d44432bb5a7753408cd43de0d`, a multi-arch index that includes linux/arm64. `gradle:9.9-jdk21` was used once to generate the wrapper. registry-api runs on `python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` (multi-arch, includes linux/arm64), with uv 0.13.10 installed from PyPI.

### Compose images

Looked up on Docker Hub on 30 Nov 2026. Each image is pinned by its multi-arch index digest, and every one includes linux/arm64 (checked with `docker buildx imagetools inspect`).

| Service | Image |
| --- | --- |
| kafka, kafka-init | `apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f` |
| postgres | `postgres:17.12@sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9` |
| objectstore, objectstore-init | `chrislusf/seaweedfs:4.56@sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d` |
| prometheus | `prom/prometheus:v3.16.0@sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06` |
| pushgateway | `prom/pushgateway:v1.11.5@sha256:bf6442633f6129d3e3f9861fa14c77bc012d74b33a1dd213d7b458b89ce3cc5d` |
| grafana | `grafana/grafana:13.2.7@sha256:9fd7619deb8923fc422f2183c3f82fc8dc2f668fd2b54b087336f597cfd92b0d` |
| scorer | `eclipse-temurin:21-jre` (see the Java section) |
| registry-api | `python:3.12-slim` (see the Java section's image note) |

**Object store: SeaweedFS, not MinIO.** MinIO stopped publishing community-edition Docker images and binaries in October 2025; the repository is source-only, and the Docker Hub API no longer returns `minio/minio`. Spec §5.1 allows SeaweedFS or Garage. SeaweedFS (Apache-2.0) runs as one container (`weed server -s3`). It also turns `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` into an S3 admin identity: anonymous requests get `AccessDenied` and a wrong key gets `SignatureDoesNotMatch`, both checked on 30 Nov 2026. All code reaches the store through boto3, so the choice can be swapped later.

**Kafka timestamp limit.** In a throwaway `apache/kafka:4.4.0` broker with default config, `kafka-configs.sh --describe --all` showed `log.message.timestamp.after.max.ms=3600000`. That confirms plan gap G5: records with 2027 event times would be rejected. Compose sets the value to `9223372036854775807`, and `scripts/demo-m0.sh` checks it.

**Kafka client and broker.** The broker runs 4.4.0, the same as the kafka-clients version Spring Boot 4.2.0 manages.

### CI (GitHub Actions)

Each action is pinned by the commit SHA of its latest release on 30 Nov 2026 (from `gh api repos/<repo>/releases/latest`).

| Action or image | Release | Pin |
| --- | --- | --- |
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `astral-sh/setup-uv` | v10.4.0, installing uv 0.13.10 | `1db35dd8eee11c5894872e0b383ae6c406cf738d` |
| `actions/setup-java` | v6.3.0, Temurin 21 | `d1374f8ac74474200d16ef8ecee22c7ae7a51880` |
| `zricethezav/gitleaks` image | v8.30.1 | `sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f` |

Before the first push, gitleaks scanned the full local history and found no leaks. It also flagged a fake `ghp_` token planted in a throwaway folder (`leaks found: 1`, exit code 1), so the CI step can fail.

## Pre-build verification checklist (spec §5.1)

| Check | Result |
| --- | --- |
| skl2onnx converts `HistGradientBoostingClassifier` at the pinned scikit-learn version | Pass, after the protobuf pin above. `py/rg_train/tests/test_onnx_conversion.py` checks that ONNX and `predict_proba` differ by at most 1e-5 on 5,000 rows, 25 features, at opset 22. The model doesn't use `categorical_features` |
| Spring Boot GA line that supports Java 21, and its Kafka client | Pass. Spring Boot 4.2.0 runs on Java 17 and later, and manages kafka-clients 4.4.0, the newest release on Maven Central. The broker image is picked to match in Task 5 |
| onnxruntime (CPU) has a build for this laptop | Pass. `onnxruntime-1.32.0.jar` contains `ai/onnxruntime/native/osx-aarch64/` and `linux-aarch64/` (plus `linux-x64` and `win-x64`) |
| Object store image and licence | MinIO fails: no community images since October 2025. Using SeaweedFS 4.56 (Apache-2.0) instead |
| Laptop specs | Recorded in `PROGRESS.md` and confirmed by Anirud |
