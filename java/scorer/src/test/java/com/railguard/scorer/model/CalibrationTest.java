package com.railguard.scorer.model;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Calibration.apply against numpy.interp (M4 plan D4): the one interpolation both sides run. */
class CalibrationTest {

  static List<Double> doubles(JsonNode array) {
    List<Double> out = new ArrayList<>();
    array.values().forEach(v -> out.add(v.asDouble()));
    return out;
  }

  @Test
  void matchesNumpyInterpOnTenThousandPoints() throws IOException {
    JsonNode cases =
        JsonMapper.builder()
            .build()
            .readTree(Files.readString(Path.of("build/test-model/calibration_cases.json")));
    Calibration calibration =
        new Calibration(doubles(cases.get("thresholds")), doubles(cases.get("values")));
    List<Double> points = doubles(cases.get("points"));
    List<Double> expected = doubles(cases.get("expected"));
    double worst = 0;
    for (int i = 0; i < points.size(); i++) {
      worst = Math.max(worst, Math.abs(calibration.apply(points.get(i)) - expected.get(i)));
    }
    assertThat(points).hasSizeGreaterThan(10_000);
    assertThat(worst).isLessThanOrEqualTo(1e-12);
  }

  @Test
  void clampsOutsideAndHitsEveryPointExactly() {
    Calibration c = new Calibration(List.of(0.1, 0.2, 0.2, 0.5), List.of(0.0, 0.3, 0.6, 0.9));
    assertThat(c.apply(-1)).isEqualTo(0.0);
    assertThat(c.apply(0.1)).isEqualTo(0.0);
    assertThat(c.apply(0.15)).isEqualTo(0.14999999999999994); // numpy.interp gives the same
    assertThat(c.apply(0.2)).isEqualTo(0.6); // numpy takes the last of tied thresholds
    assertThat(c.apply(0.35)).isEqualTo(0.75);
    assertThat(c.apply(0.5)).isEqualTo(0.9);
    assertThat(c.apply(2)).isEqualTo(0.9);
  }
}
