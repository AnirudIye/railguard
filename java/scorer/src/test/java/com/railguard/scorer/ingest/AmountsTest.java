package com.railguard.scorer.ingest;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.stream.Stream;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Java parses the shared amounts table exactly as Python formats it (contracts/samples). */
class AmountsTest {

  private static final JsonMapper MAPPER = JsonMapper.builder().build();

  static Stream<JsonNode> rows() throws IOException {
    try (InputStream in =
        AmountsTest.class.getResourceAsStream("/contracts/samples/amounts.jsonl")) {
      String text = new String(in.readAllBytes(), StandardCharsets.UTF_8);
      // XSD_INVALID rows never reach the amount parser: the XSD rejects them first (rule D1).
      return text
          .lines()
          .filter(line -> !line.isBlank())
          .map(MAPPER::readTree)
          .filter(row -> !"XSD_INVALID".equals(row.path("error_code").asString(null)))
          .toList()
          .stream();
    }
  }

  @ParameterizedTest(name = "{0}")
  @MethodSource("rows")
  void parsesLikeTheSharedTable(JsonNode row) {
    String text = row.get("text").asString();
    if (row.has("cents")) {
      assertThat(Amounts.parseCents(text)).isEqualTo(row.get("cents").asLong());
    } else {
      assertThatThrownBy(() -> Amounts.parseCents(text))
          .isInstanceOfSatisfying(
              IngestException.class,
              e ->
                  assertThat(e.code())
                      .isEqualTo(ErrorCode.valueOf(row.get("error_code").asString())));
    }
  }
}
