package com.railguard.scorer.ingest;

import static org.assertj.core.api.Assertions.assertThat;

import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.SpecificationVersion;
import com.railguard.scorer.decision.Decision;
import com.railguard.scorer.decision.ShadowScore;
import java.io.IOException;
import java.io.InputStream;
import java.net.URISyntaxException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Golden JSON samples round-trip through the Java records and still match the schemas. */
class ContractRecordsTest {

  private static final JsonMapper MAPPER = JsonMapper.builder().build();
  private static final Map<String, Class<?>> RECORDS =
      Map.of(
          "payment_event", PaymentEvent.class,
          "decision", Decision.class,
          "dlq_record", DlqRecord.class,
          "shadow_score", ShadowScore.class);

  static Stream<Arguments> validSamples() throws IOException, URISyntaxException {
    Path root = Path.of(ContractRecordsTest.class.getResource("/contracts/samples/json").toURI());
    List<Arguments> found = new java.util.ArrayList<>();
    for (String name : RECORDS.keySet()) {
      try (Stream<Path> files = Files.list(root.resolve(name))) {
        files
            .filter(p -> p.getFileName().toString().startsWith("valid-"))
            .sorted()
            .forEach(p -> found.add(Arguments.of(name, p)));
      }
    }
    assertThat(found).hasSizeGreaterThanOrEqualTo(RECORDS.size());
    return found.stream();
  }

  @ParameterizedTest(name = "{0} {1}")
  @MethodSource("validSamples")
  void validSampleRoundTripsAndMatchesSchema(String name, Path sample) throws IOException {
    JsonNode original = MAPPER.readTree(Files.readString(sample));
    Object record = MAPPER.treeToValue(original, RECORDS.get(name));
    // Re-read the written JSON so int/long node types compare the same way on both sides.
    JsonNode written = MAPPER.readTree(MAPPER.writeValueAsString(record));
    assertThat(written).isEqualTo(original);

    try (InputStream schemaFile =
        ContractRecordsTest.class.getResourceAsStream(
            "/contracts/schemas/" + name + ".v1.schema.json")) {
      Schema schema =
          SchemaRegistry.withDefaultDialect(SpecificationVersion.DRAFT_2020_12)
              .getSchema(schemaFile);
      assertThat(schema.validate(written)).isEmpty();
    }
  }

  @ParameterizedTest
  @org.junit.jupiter.params.provider.ValueSource(strings = {"valid", "invalid"})
  void lifecycleEventSamplesMatchTheirSchema(String kind) throws IOException, URISyntaxException {
    Path dir =
        Path.of(
            ContractRecordsTest.class
                .getResource("/contracts/samples/json/lifecycle_event")
                .toURI());
    try (InputStream schemaFile =
            ContractRecordsTest.class.getResourceAsStream(
                "/contracts/schemas/lifecycle_event.v1.schema.json");
        Stream<Path> files = Files.list(dir)) {
      Schema schema =
          SchemaRegistry.withDefaultDialect(SpecificationVersion.DRAFT_2020_12)
              .getSchema(schemaFile);
      List<Path> samples =
          files.filter(p -> p.getFileName().toString().startsWith(kind + "-")).sorted().toList();
      assertThat(samples).isNotEmpty();
      for (Path p : samples) {
        assertThat(schema.validate(MAPPER.readTree(Files.readString(p))).isEmpty())
            .as(p.getFileName().toString())
            .isEqualTo(kind.equals("valid"));
      }
    }
  }

  @Test
  void dlqRecordTruncatesDetailAndRaw() {
    DlqRecord rec =
        DlqRecord.of(1L, ErrorCode.PARSE_ERROR, "d".repeat(600), "r".repeat(70_000), 0, 0L);
    assertThat(rec.errorDetail()).hasSize(500);
    assertThat(rec.raw()).hasSize(65_536);
  }

  @Test
  void dlqRecordTruncationNeverSplitsASurrogatePair() {
    String detail = "d".repeat(499) + "😀"; // emoji straddles the 500-char limit
    DlqRecord rec = DlqRecord.of(1L, ErrorCode.PARSE_ERROR, detail, "", 0, 0L);
    assertThat(rec.errorDetail()).hasSize(499);
    assertThat(Character.isHighSurrogate(rec.errorDetail().charAt(498))).isFalse();
  }
}
