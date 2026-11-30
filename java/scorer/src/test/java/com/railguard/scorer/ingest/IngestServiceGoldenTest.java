package com.railguard.scorer.ingest;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Every golden pacs.008 sample gets the outcome recorded in expected.json (rule D1). */
class IngestServiceGoldenTest {

  private static final JsonMapper MAPPER = JsonMapper.builder().build();
  static final IngestService INGEST = IngestService.fromClasspath();

  static byte[] sample(String name) throws IOException {
    try (InputStream in =
        IngestServiceGoldenTest.class.getResourceAsStream("/contracts/samples/pacs008/" + name)) {
      return in.readAllBytes();
    }
  }

  static Stream<Arguments> samples() throws IOException {
    JsonNode expected;
    try (InputStream in =
        IngestServiceGoldenTest.class.getResourceAsStream(
            "/contracts/samples/pacs008/expected.json")) {
      expected = MAPPER.readTree(in);
    }
    List<Arguments> found = new ArrayList<>();
    for (Map.Entry<String, JsonNode> entry : expected.properties()) {
      found.add(Arguments.of(entry.getKey(), entry.getValue()));
    }
    assertThat(found).hasSizeGreaterThanOrEqualTo(16);
    return found.stream();
  }

  @ParameterizedTest(name = "{0}")
  @MethodSource("samples")
  void sampleGetsItsExpectedOutcome(String name, JsonNode expected) throws IOException {
    IngestResult result = INGEST.ingest(sample(name));
    if ("OK".equals(expected.get("outcome").asString())) {
      PaymentEvent want = MAPPER.treeToValue(expected.get("payment_event"), PaymentEvent.class);
      assertThat(result).isEqualTo(new IngestResult.Ok(want));
    } else {
      assertThat(result).isInstanceOf(IngestResult.Rejected.class);
      IngestResult.Rejected rejected = (IngestResult.Rejected) result;
      assertThat(rejected.code())
          .as(rejected.detail())
          .isEqualTo(ErrorCode.valueOf(expected.get("error_code").asString()));
      assertThat(rejected.detail()).isNotBlank();
    }
  }
}
