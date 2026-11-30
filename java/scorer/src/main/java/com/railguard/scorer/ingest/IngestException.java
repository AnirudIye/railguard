package com.railguard.scorer.ingest;

/** A reason to send an inbound message to the DLQ. */
public final class IngestException extends RuntimeException {

  private static final long serialVersionUID = 1L;

  private final ErrorCode code;

  public IngestException(ErrorCode code, String detail) {
    super(detail);
    this.code = code;
  }

  public ErrorCode code() {
    return code;
  }
}
