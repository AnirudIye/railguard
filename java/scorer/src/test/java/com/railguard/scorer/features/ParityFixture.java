package com.railguard.scorer.features;

import com.railguard.scorer.ingest.IngestResult;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.ingest.PaymentEvent;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.zip.GZIPInputStream;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * A parity fixture from rg-features export-fixture (M4 plan D3): payments as the scorer receives
 * them, and the reference features for exactly those payments, both from a cold start.
 */
public final class ParityFixture {

  /** The 15 count, flag and hour features, which must match exactly. */
  public static final Set<String> INTEGER_FEATURES =
      Set.of(
          "is_round_amount",
          "hour_local",
          "is_night",
          "cross_institution",
          "remit_keyword",
          "dbt_out_count_1h",
          "dbt_out_count_24h",
          "dbt_new_payee",
          "dbt_new_payees_24h",
          "dbt_distinct_payees_24h",
          "cdt_in_count_1h",
          "cdt_in_count_24h",
          "cdt_distinct_senders_24h",
          "cdt_out_count_1h",
          "pair_count_90d");

  public static final Path SMALL = Path.of("src/test/resources/fixtures/parity-small");
  private static final JsonMapper JSON = JsonMapper.builder().build();

  /** One payment: its Kafka key, event time, raw XML, parsed event and expected features. */
  public record Case(
      String key,
      long eventMs,
      String uetr,
      String xml,
      PaymentEvent event,
      List<Double> expected) {
    public byte[] xmlBytes() {
      return xml.getBytes(StandardCharsets.UTF_8);
    }
  }

  /** Mismatching payments, by feature, under the M3 tolerances. */
  public record Report(int payments, int mismatchedPayments, List<String> examples) {}

  private ParityFixture() {}

  public static List<Case> load(Path dir) throws IOException {
    List<JsonNode> events = lines(dir, "events.jsonl");
    List<JsonNode> expected = lines(dir, "expected.jsonl");
    IngestService ingest = IngestService.fromClasspath();
    List<Case> cases = new ArrayList<>(events.size());
    for (int i = 0; i < events.size(); i++) {
      JsonNode e = events.get(i);
      String xml = e.get("xml").asString();
      if (!(ingest.ingest(xml.getBytes(StandardCharsets.UTF_8))
          instanceof IngestResult.Ok(PaymentEvent event))) {
        throw new IllegalStateException("fixture payment " + i + " does not ingest");
      }
      List<Double> want = new ArrayList<>(FeatureSpec.SIZE);
      expected.get(i).get("features").values().forEach(v -> want.add(v.asDouble()));
      cases.add(
          new Case(
              e.get("key").asString(),
              e.get("event_ms").asLong(),
              e.get("uetr").asString(),
              xml,
              event,
              want));
    }
    return cases;
  }

  /** Compares actual[i] with cases[i].expected on the given feature indexes. */
  public static Report compare(
      FeatureSpec spec, List<Case> cases, List<double[]> actual, int[] indexes) {
    int mismatched = 0;
    List<String> examples = new ArrayList<>();
    for (int i = 0; i < cases.size(); i++) {
      boolean bad = false;
      for (int f : indexes) {
        double got = actual.get(i)[f];
        double want = cases.get(i).expected().get(f);
        String name = spec.names().get(f);
        boolean ok =
            INTEGER_FEATURES.contains(name)
                ? got == want
                : Math.abs(got - want) <= 1e-12 + 1e-9 * Math.abs(want);
        if (!ok) {
          bad = true;
          if (examples.size() < 10) {
            examples.add(
                cases.get(i).uetr() + " " + name + ": online " + got + ", reference " + want);
          }
        }
      }
      if (bad) {
        mismatched++;
      }
    }
    return new Report(cases.size(), mismatched, examples);
  }

  private static List<JsonNode> lines(Path dir, String name) throws IOException {
    Path plain = dir.resolve(name);
    InputStream in =
        Files.exists(plain)
            ? Files.newInputStream(plain)
            : new GZIPInputStream(Files.newInputStream(dir.resolve(name + ".gz")));
    List<JsonNode> out = new ArrayList<>();
    try (BufferedReader reader =
        new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
      for (String line = reader.readLine(); line != null; line = reader.readLine()) {
        out.add(JSON.readTree(line));
      }
    }
    return out;
  }
}
