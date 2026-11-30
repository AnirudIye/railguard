# Railguard progress

The build log for Railguard. The brief is [RAILGUARD_SPEC.md](RAILGUARD_SPEC.md) and the plan is [docs/superpowers/plans/2026-11-30-railguard.md](docs/superpowers/plans/2026-11-30-railguard.md). New entries go at the bottom, in the format from spec §2.2.

## Laptop

Confirmed by Anirud on 30 Nov 2026.

| Item | Value |
| --- | --- |
| CPU | Apple M5 Pro, 15 cores |
| RAM | 24 GB |
| OS | macOS 27.2.1, arm64 |
| Docker | Colima VM (vz, aarch64), 8 CPUs, 10 GiB, 100 GiB disk; Docker server 29.5.2 |

## Answers to open questions

Answered by Anirud on 30 Nov 2026 (spec §16.2 plus the plan's M0 blockers).

1. Laptop specs: confirmed, as above.
2. GitHub: private repo `AnirudIye/railguard`. Set up CI now. Push only when Anirud asks.
3. M10 (credit model): decide after M9.
4. Identities: keep `anirud.dev` and `anirud.validator`.
5. Java: stay on 21.
6. JDK: Temurin 21 through Homebrew (`brew install --cask temurin@21`, which Anirud runs because it needs his password).
7. Gradle: the wrapper may download the Gradle distribution from services.gradle.org, pinned by sha256.
8. Commits: author `AnirudIye` with the GitHub noreply email. No AI co-author or attribution lines.

## Stubs in place

None yet.

## Open

None yet.
