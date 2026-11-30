package com.railguard.scorer.ingest;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/** A rejected inbound message: contract dlq_record.v1 (spec 6.2). */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public record DlqRecord(
    long receivedAtWall,
    ErrorCode errorCode,
    String errorDetail,
    String raw,
    int kafkaPartition,
    long kafkaOffset) {

  static final int MAX_DETAIL_CHARS = 500;
  static final int MAX_RAW_CHARS = 65_536;

  /** Builds a record with errorDetail and raw cut to the schema's maximum lengths. */
  public static DlqRecord of(
      long receivedAtWall,
      ErrorCode errorCode,
      String errorDetail,
      String raw,
      int kafkaPartition,
      long kafkaOffset) {
    return new DlqRecord(
        receivedAtWall,
        errorCode,
        truncate(errorDetail, MAX_DETAIL_CHARS),
        truncate(raw, MAX_RAW_CHARS),
        kafkaPartition,
        kafkaOffset);
  }

  private static String truncate(String text, int max) {
    if (text.length() <= max) {
      return text;
    }
    int end = Character.isHighSurrogate(text.charAt(max - 1)) ? max - 1 : max;
    return text.substring(0, end);
  }
}
