package com.railguard.scorer.topology;

import tools.jackson.databind.json.JsonMapper;

/** The one shared, thread-safe JSON mapper for Kafka values. */
final class Json {

  private static final JsonMapper MAPPER = JsonMapper.builder().build();

  private Json() {}

  static byte[] bytes(Object value) {
    return MAPPER.writeValueAsBytes(value);
  }
}
