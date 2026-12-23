# ADR-008: Exactly-once processing plus UETR dedupe

Status: accepted, 30 Nov 2026 (M1)

## Context

A real-time rail payment is irrevocable, and a duplicated or lost decision is a real error. The scorer has to tolerate three things:

- the same message delivered twice by the rail (a resend)
- the same record processed twice by Kafka (a retry after a crash)
- malformed or hostile input

The UETR stays the same for a payment's whole life (spec §3.2), so it is the natural dedupe key.

## Decision

- **Exactly-once v2.** Kafka Streams runs with `processing.guarantee=exactly_once_v2`. Consumed offsets, state-store changelogs and output records commit in one transaction, so a crash can't produce a duplicate or lost decision.
- **UETR dedupe.** A persistent RocksDB key-value store, `uetr-seen`, maps each UETR to its event time and is backed by a compact changelog. A UETR already in the store is dropped and counted in `railguard_duplicates_dropped`.
  - Once a simulated day (every simulated hour until 21 Dec 2026), a scan deletes the entries that are more than 7 days old. It takes the time from the middle date of every 1,001 payments on the partition. Kafka Streams' own stream time is the latest date it has seen, and until 22 Dec 2026 that set the scan: one payment dated 2999 made its partition forget every UETR, and no scan ran after it.
  - There are no windowed stores: their changelogs use time-based deletion, which breaks on simulated timestamps (ADR-002).
- **Rejections never crash the stream.** Values are read as raw bytes, so deserialization can't fail, and every problem becomes a DLQ record inside the topology.
- **DLQ classification order.** The first failing check decides the code:

| # | Check | Code |
| --- | --- | --- |
| 1 | Larger than 65,536 bytes | PARSE_ERROR |
| 2 | Not valid UTF-8 | PARSE_ERROR |
| 3 | DOCTYPE, entity reference, or not well-formed | PARSE_ERROR |
| 4 | Root namespace isn't pacs.008.001.08 | XSD_INVALID |
| 5 | Not exactly one transaction (`NbOfTxs` and the `CdtTrfTxInf` count) | PARSE_ERROR |
| 6 | UETR missing | MISSING_UETR |
| 7 | UETR not a lowercase UUID v4 | BAD_UETR_FORMAT |
| 8 | XSD validation fails | XSD_INVALID |
| 9 | Currency isn't CAD | UNSUPPORTED_CURRENCY |
| 10 | Amount isn't digits with at most 2 decimals, is zero, or overflows `long` cents | PARSE_ERROR |
| 11 | A Railguard-required field is missing or out of format | PARSE_ERROR |

  - Rule 11 covers InstrId, TxId, the names, and the fictional account and agent formats, plus a `CreDtTm` with no UTC offset or outside the years 1970 to 9999 in UTC.
  - The UETR checks run before the XSD, because the XSD's own UETR pattern would otherwise turn every bad UETR into `XSD_INVALID`.
  - A negative amount fails the XSD (minimum 0).
  - A 3-decimal or zero amount passes the XSD, so the scorer rejects it itself (zero amount confirmed by Anirud, 30 Nov 2026).
  - `contracts/samples/pacs008/expected.json` pins the expected code for every golden sample, in both languages.
- **XML is locked down.**
  - StAX runs with `SUPPORT_DTD=false` and no external entities, and rejects any DTD or entity-reference event.
  - The XSD `Validator` disallows DOCTYPEs and blocks external DTD and schema access.
  - Python's lxml parser has `resolve_entities=False`, `no_network=True` and `load_dtd=False`.
- **Graceful stops leave the consumer group** (`CloseOptions` `LEAVE_GROUP`), so a replacement scorer takes over at once.

## Alternatives considered

- **At-least-once plus dedupe only.** Simpler and faster, but a crash between writing a decision and committing the offset would emit the decision twice. Dedupe catches resent messages, not reprocessed ones.
- **Dedupe on EndToEndId or MsgId.** Those are set by the sender and aren't guaranteed unique across a payment's life. The UETR is (spec §3.2).
- **A windowed store for dedupe.** Built-in retention, but time-based changelog deletion breaks on simulated event times (ADR-002).
- **Validating the XSD first.** One less pass, but `BAD_UETR_FORMAT` could then never appear.

## Consequences

- **Dedupe is per partition.** The input is keyed by debtor account, so a reused UETR arriving under a different debtor key lands in another partition's store and isn't caught. Real resends keep the debtor, so this is accepted and listed here as a known limit.
- **Changelog restore is tested.** `ScorerKafkaIntegrationTest` restarts the scorer with an empty local state directory and checks that a duplicate is still dropped. A check that disables the changelog makes that test fail.
- **Each eviction reads the whole store on the stream thread.** M7 measured a p99 of 85 to 89.5 ms a scan at about 1.2 million entries (2901c1e, synthetic data, Apple M5 Pro, Colima 8 CPUs and 10 GiB, 1,000 payments a second). The scan ran every simulated hour then, and a replay at that rate passes an hour in seconds, so a 10-minute run made 406 to 521 scans. Once a simulated day makes 24 times fewer, and a UETR is remembered for 7 to 8 days instead of 7 days and up to an hour. A scan still grows with the store. A rail with many more than a million payments a week would need its entries grouped by day, so that a day can be dropped without a scan.
- **Commit interval and latency (gap G4).** Spec §9.7 measures end-to-end latency from `rg-sent-at` to `decided_at_wall`. In M1's single sub-topology, the input comes from a non-transactional producer, so the commit interval enters only indirectly. M4's two repartition hops each wait for the previous transaction to commit, so expect the interval to matter much more there.

  Measured on 30 Nov 2026 on the dev laptop (Apple M5 Pro, Colima VM with 8 CPUs and 10 GiB), 3 stream threads, 6 inbound partitions. One dev sim-day was replayed at a steady 200 payments/s, one run per setting, M1 code at commit ac709a3. This is an early signal, not a claim:

| `commit.interval.ms` | Payments | Lost | p50 | p95 | p99 | max |
| --- | --- | --- | --- | --- | --- | --- |
| 100 | 12,577 | 0 | 14 ms | 16 ms | 17 ms | 70 ms |
| 10 | 12,609 | 0 | 8 ms | 11 ms | 12 ms | 268 ms |

  M4 measured it with the full topology on 3 Dec 2026 (same laptop; 3 stream threads; 6 partitions; model v4; host clock, receipt minus `rg-sent-at`, because the Colima VM's clock skews `decided_at_wall`). One dev sim-day (19,086 payments) at a steady 1,000 payments a second, one run per setting. The reorder buffer's grace (ADR-010) adds to each of the two hops:

| `commit.interval.ms` | Reorder grace | p50 | p95 | p99 | max |
| --- | --- | --- | --- | --- | --- |
| 100 | none | 216 ms | 321 ms | 594 ms | 791 ms |
| 100 | 100 ms | 469 ms | 573 ms | 696 ms | 882 ms |
| 20 | 100 ms | 266 ms | 577 ms | 1,251 ms | 1,471 ms |
| 10 | 50 ms | 143 ms | 570 ms | 1,179 ms | 1,386 ms |
| 10 | 100 ms | 245 ms | 686 ms | 1,317 ms | 1,503 ms |

  The scorer has defaulted to 10 ms since M4, because shorter commits keep the hops' input closer to event-time order (ADR-010). The §9.7 p99 target of 100 ms was missed at every setting then. ADR-018 later lowered the default to 5 ms and met the target (75 ms at the median `steady-1000` run on the same laptop, 57d83b2).

  M7's latency sweeps (ADR-010) measured a 10 ms commit at commits d2faa87 (9 Dec 2026), d0e6dcb and f2f6ace (both 10 Dec 2026). They measured a 5 ms commit at graces of 30 and 50 ms (d0e6dcb), with the 50 ms grace repeated at f2f6ace, and a 2 ms commit at a 50 ms grace only (d0e6dcb). All used synthetic data on the same laptop (Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, Docker sees 9.7 GiB), the `sweep` profile (1,000 payments a second for 180 s) and rules-only decisions.

  The 10 ms default stayed until ADR-018 (21 Dec 2026), which halved it: payments no longer wait out the grace, so the commit interval is a larger part of what's left. With the 100 ms grace, 10 ms gave p99 279 ms (d2faa87), 265 ms (d0e6dcb) and 268 ms (f2f6ace).

  At a 50 ms grace, the mismatch on the 50,000-payment slice was:
  - with a 5 ms commit, 16 payments with a feature off (0.032%, d0e6dcb), but 99 (0.198%, f2f6ace) on the repeat, which is over the 0.1% limit;
  - with a 10 ms commit, 0.128% (d2faa87);
  - with a 2 ms commit, 0.300% (d0e6dcb).

  The 5 ms commit's p99 was 156 ms (d0e6dcb) and 157 ms (f2f6ace). With no grace, the exactly-once path alone gave p50 38 ms and p99 56 ms (d2faa87), but 12.2% of payments had a feature different from the reference.
