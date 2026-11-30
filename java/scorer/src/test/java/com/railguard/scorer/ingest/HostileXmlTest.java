package com.railguard.scorer.ingest;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.assertTimeoutPreemptively;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Arrays;
import org.junit.jupiter.api.Test;

/** Hostile or broken input goes to the DLQ without hurting the scorer (spec 12.6). */
class HostileXmlTest {

  private static final IngestService INGEST = IngestServiceGoldenTest.INGEST;

  private static IngestResult.Rejected rejected(byte[] value) {
    IngestResult result = INGEST.ingest(value);
    assertThat(result).isInstanceOf(IngestResult.Rejected.class);
    return (IngestResult.Rejected) result;
  }

  private static String valid01() throws IOException {
    return new String(IngestServiceGoldenTest.sample("valid-01.xml"), StandardCharsets.UTF_8);
  }

  @Test
  void deepBillionLaughsIsRejectedQuickly() throws IOException {
    StringBuilder dtd = new StringBuilder("<!DOCTYPE Document [<!ENTITY e0 \"lol\">");
    for (int i = 1; i <= 10; i++) {
      dtd.append("<!ENTITY e").append(i).append(" \"").append(("&e" + (i - 1) + ";").repeat(10));
      dtd.append("\">");
    }
    dtd.append("]>\n");
    String xml = valid01().replaceFirst("\n", "\n" + dtd).replace("INVOICE 4471", "&e10;");
    assertTimeoutPreemptively(
        Duration.ofSeconds(2),
        () ->
            assertThat(rejected(xml.getBytes(StandardCharsets.UTF_8)).code())
                .isEqualTo(ErrorCode.PARSE_ERROR));
  }

  @Test
  void externalEntityIsNeverRead() throws IOException {
    IngestResult.Rejected r =
        rejected(IngestServiceGoldenTest.sample("invalid-doctype-entity.xml"));
    assertThat(r.code()).isEqualTo(ErrorCode.PARSE_ERROR);
    assertThat(r.detail()).doesNotContain("root:");
  }

  @Test
  void oversizeMessageIsRejectedBeforeParsing() {
    byte[] huge = new byte[10 * 1024 * 1024];
    Arrays.fill(huge, (byte) 'x');
    IngestResult.Rejected r = rejected(huge);
    assertThat(r.code()).isEqualTo(ErrorCode.PARSE_ERROR);
    assertThat(r.detail()).contains("65536");
    assertThat(r.rawLossy()).hasSizeLessThanOrEqualTo(65_536);
  }

  @Test
  void invalidUtf8IsRejectedWithLossyRaw() throws IOException {
    IngestResult.Rejected r = rejected(IngestServiceGoldenTest.sample("invalid-not-utf8.xml"));
    assertThat(r.code()).isEqualTo(ErrorCode.PARSE_ERROR);
    assertThat(r.rawLossy()).contains("SIM PERSON").contains("�");
  }

  @Test
  void plainTextAndEmptyAreParseErrors() {
    assertThat(rejected("hello, not xml".getBytes(StandardCharsets.UTF_8)).code())
        .isEqualTo(ErrorCode.PARSE_ERROR);
    assertThat(rejected(new byte[0]).code()).isEqualTo(ErrorCode.PARSE_ERROR);
  }

  @Test
  void twoTransactionsInOneMessageAreRejected() throws IOException {
    String xml = valid01();
    int start = xml.indexOf("<CdtTrfTxInf>");
    int end = xml.indexOf("</CdtTrfTxInf>") + "</CdtTrfTxInf>".length();
    String twice = xml.substring(0, end) + xml.substring(start, end) + xml.substring(end);
    assertThat(rejected(twice.getBytes(StandardCharsets.UTF_8)).code())
        .isEqualTo(ErrorCode.PARSE_ERROR);
  }

  @Test
  void accountOutsideTheFictionalInstitutionsIsRejected() throws IOException {
    String xml = valid01().replace("CA-905-000000012345", "CA-001-000000012345");
    IngestResult.Rejected r = rejected(xml.getBytes(StandardCharsets.UTF_8));
    assertThat(r.code()).isEqualTo(ErrorCode.PARSE_ERROR);
    assertThat(r.detail()).contains("CA-001-000000012345");
  }

  @Test
  void creationTimeWithoutUtcOffsetIsRejected() throws IOException {
    String xml = valid01().replace("2027-01-04T08:15:02.120Z", "2027-01-04T08:15:02.120");
    assertThat(rejected(xml.getBytes(StandardCharsets.UTF_8)).code())
        .isEqualTo(ErrorCode.PARSE_ERROR);
  }

  @Test
  void creationTimeWithOffsetIsNormalisedToUtcMillis() throws IOException {
    String xml = valid01().replace("2027-01-04T08:15:02.120Z", "2027-01-04T03:15:02.12-05:00");
    IngestResult result = INGEST.ingest(xml.getBytes(StandardCharsets.UTF_8));
    assertThat(result).isInstanceOf(IngestResult.Ok.class);
    assertThat(((IngestResult.Ok) result).event().createdAt())
        .isEqualTo("2027-01-04T08:15:02.120Z");
  }
}
