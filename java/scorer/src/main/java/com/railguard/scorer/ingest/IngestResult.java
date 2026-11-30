package com.railguard.scorer.ingest;

/** Outcome of ingesting one inbound message. */
public sealed interface IngestResult permits IngestResult.Ok, IngestResult.Rejected {

  /** A valid payment. */
  record Ok(PaymentEvent event) implements IngestResult {}

  /** A message for the DLQ; rawLossy is the message decoded as UTF-8 with replacement. */
  record Rejected(ErrorCode code, String detail, String rawLossy) implements IngestResult {}
}
