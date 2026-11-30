package com.railguard.scorer.ingest;

/** Why an inbound message went to the DLQ (contract dlq_record.v1, spec 6.2). */
public enum ErrorCode {
  XSD_INVALID,
  PARSE_ERROR,
  UNSUPPORTED_CURRENCY,
  MISSING_UETR,
  BAD_UETR_FORMAT
}
