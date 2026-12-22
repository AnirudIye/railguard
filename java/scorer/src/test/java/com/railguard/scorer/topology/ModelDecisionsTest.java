package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.features.ParityFixture;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.model.LoadedModel;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.model.ReasonCodes;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.TestOutputTopic;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.test.TestRecord;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Live model decisions through the whole topology (spec 8.6, 9.3; M4 plan D6). */
class ModelDecisionsTest {

  static final JsonMapper JSON = JsonMapper.builder().build();
  static final Path TEST_MODEL = Path.of("build/test-model");
  @TempDir Path stateDir;

  record Run(List<JsonNode> decisions, List<JsonNode> shadow) {}

  static Run run(List<ParityFixture.Case> cases, ModelHolder holder, Path stateDir)
      throws IOException {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "railguard-scorer-model");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    config.put(StreamsConfig.STATE_DIR_CONFIG, stateDir.toString());
    try (TopologyTestDriver driver =
        new TopologyTestDriver(
            ScorerTopology.build(
                ScorerTopologyTest.properties(),
                IngestService.fromClasspath(),
                ScorerTopologyTest.rules(),
                () -> 0L,
                new SimpleMeterRegistry(),
                holder,
                ScorerTopologyTest.ALL_READ),
            config)) {
      TestInputTopic<String, byte[]> inbound =
          driver.createInputTopic(
              "payments.inbound.v1", new StringSerializer(), new ByteArraySerializer());
      TestOutputTopic<String, byte[]> decisions =
          driver.createOutputTopic(
              "payments.decisions.v1", new StringDeserializer(), new ByteArrayDeserializer());
      TestOutputTopic<String, byte[]> shadow =
          driver.createOutputTopic(
              "payments.shadow.v1", new StringDeserializer(), new ByteArrayDeserializer());
      List<JsonNode> out = new ArrayList<>();
      List<JsonNode> shadows = new ArrayList<>();
      for (ParityFixture.Case c : cases) {
        inbound.pipeInput(new TestRecord<>(c.key(), c.xmlBytes(), null, c.eventMs()));
        for (byte[] v : decisions.readValuesToList()) {
          out.add(JSON.readTree(v));
        }
        for (byte[] v : shadow.readValuesToList()) {
          shadows.add(JSON.readTree(v));
        }
      }
      return new Run(out, shadows);
    }
  }

  /** Python's score and model reason codes for each fixture payment, by UETR. */
  static Map<String, JsonNode> scoredByPython() throws IOException {
    Map<String, JsonNode> out = new HashMap<>();
    for (String line : Files.readAllLines(TEST_MODEL.resolve("scored.jsonl"))) {
      JsonNode row = JSON.readTree(line);
      out.put(row.get("uetr").asString(), row);
    }
    return out;
  }

  static List<String> strings(JsonNode array) {
    return array.valueStream().map(JsonNode::asString).toList();
  }

  @Test
  void everyPaymentIsScoredByTheModelAsPythonScoresIt() throws Exception {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1));
    LoadedModel model = LoadedModel.load(TEST_MODEL, FeatureSpec.load());
    holder.swapChampion(model);
    Run run = run(cases, holder, stateDir);
    Map<String, JsonNode> expected = scoredByPython();
    Map<String, String> ruleCodes =
        Map.of(
            "R001", "NEW_PAYEE_HIGH_AMOUNT",
            "R002", "MANY_NEW_PAYEES",
            "R003", "YOUNG_ACCOUNT",
            "R004", "FAST_FORWARDING");
    int byModel = 0;
    int byRulesAlone = 0;
    assertThat(run.decisions()).hasSize(cases.size());
    assertThat(run.shadow()).isEmpty();
    Map<String, Integer> outcomes = new HashMap<>();
    double worst = 0;
    for (JsonNode d : run.decisions()) {
      assertThat(d.get("mode").asString()).isEqualTo("MODEL");
      assertThat(d.get("model_name").asString()).isEqualTo("fraud_gbm");
      assertThat(d.get("model_version").asInt()).isEqualTo(1);
      assertThat(ScorerTopologyTest.schema("decision").validate(d)).isEmpty();
      double score = d.get("score").asDouble();
      JsonNode python = expected.get(d.get("uetr").asString());
      worst = Math.max(worst, Math.abs(score - python.get("calibrated").asDouble()));
      String outcome = d.get("decision").asString();
      outcomes.merge(outcome, 1, Integer::sum);
      if (score >= model.meta().tHold()) {
        assertThat(outcome).isNotEqualTo("ALLOW");
      }
      List<String> modelCodes = strings(python.get("reasons"));
      List<String> rules = strings(d.get("rules_fired")).stream().map(ruleCodes::get).toList();
      boolean heldByModel = score >= model.meta().tHold();
      if (outcome.equals("ALLOW")) {
        assertThat(d.get("reasons").size()).isZero();
      } else { // the rules' codes, then Python's for the model, if the model itself held it
        assertThat(strings(d.get("reasons")))
            .isEqualTo(ReasonCodes.join(rules, heldByModel ? modelCodes : List.of()));
        byModel += heldByModel && !modelCodes.isEmpty() ? 1 : 0;
        byRulesAlone += !heldByModel && !modelCodes.isEmpty() ? 1 : 0;
      }
    }
    assertThat(byModel).as("held by the model, with a code").isPositive();
    assertThat(byRulesAlone).as("held by rules alone, the model's codes left out").isPositive();
    assertThat(worst).as("largest |Java - Python| calibrated score").isLessThanOrEqualTo(1e-12);
    assertThat(outcomes).containsKeys("ALLOW", "HOLD");
    holder.close();
  }

  @Test
  void aShadowModelWritesOneScorePerPaymentAndChangesNoDecision() throws Exception {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL).subList(0, 600);
    ModelHolder plain = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1));
    plain.swapChampion(LoadedModel.load(TEST_MODEL, FeatureSpec.load()));
    Run without = run(cases, plain, stateDir.resolve("a"));
    ModelHolder withShadow = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1));
    withShadow.swapChampion(LoadedModel.load(TEST_MODEL, FeatureSpec.load()));
    withShadow.setShadow(LoadedModel.load(TEST_MODEL, FeatureSpec.load()));
    Run with = run(cases, withShadow, stateDir.resolve("b"));
    assertThat(with.decisions()).isEqualTo(without.decisions());
    assertThat(with.shadow()).hasSize(cases.size());
    for (int i = 0; i < cases.size(); i++) {
      JsonNode s = with.shadow().get(i);
      JsonNode d = with.decisions().get(i);
      assertThat(ScorerTopologyTest.schema("shadow_score").validate(s)).isEmpty();
      assertThat(s.get("uetr").asString()).isEqualTo(d.get("uetr").asString());
      assertThat(s.get("champion_version").asInt()).isEqualTo(1);
      assertThat(s.get("champion_decision").asString()).isEqualTo(d.get("decision").asString());
      assertThat(s.get("would_decide").asString())
          .isEqualTo(d.get("decision").asString()); // same model
      assertThat(s.get("score").asDouble()).isEqualTo(d.get("score").asDouble());
    }
    plain.close();
    withShadow.close();
  }

  /** The test model with its meta's feature_spec_version set to version, in its own folder. */
  static Path asSpec(String version, Path dir) throws IOException {
    Files.createDirectories(dir);
    Files.copy(TEST_MODEL.resolve("model.onnx"), dir.resolve("model.onnx"));
    tools.jackson.databind.node.ObjectNode meta =
        (tools.jackson.databind.node.ObjectNode)
            JSON.readTree(Files.readString(TEST_MODEL.resolve("model_meta.json")));
    meta.put("feature_spec_version", version);
    Files.writeString(dir.resolve("model_meta.json"), JSON.writeValueAsString(meta));
    return dir;
  }

  static double age(JsonNode decision, int index) {
    return decision.get("features").get(index).asDouble();
  }

  static final int DBT_AGE = FeatureSpec.load().index("dbt_age_days");
  static final int CDT_AGE = FeatureSpec.load().index("cdt_age_days");

  /** The capped copy of a logged v1 vector, as float32: the input a v2 model sees. */
  static float[] capped(JsonNode v1Decision) {
    float[] x = new float[FeatureSpec.SIZE];
    for (int i = 0; i < x.length; i++) {
      double v = v1Decision.get("features").get(i).asDouble();
      x[i] = (float) (i == DBT_AGE || i == CDT_AGE ? Math.min(v, 14.0) : v);
    }
    return x;
  }

  @Test
  void aV2ChampionScoresCappedAgesAndLogsItsOwnVector() throws Exception {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL); // ages reach 90 days
    ModelHolder v1Holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1));
    v1Holder.swapChampion(LoadedModel.load(TEST_MODEL, FeatureSpec.load()));
    Run v1 = run(cases, v1Holder, stateDir.resolve("a"));
    ModelHolder v2Holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1));
    LoadedModel v2Model = LoadedModel.load(asSpec("v2", stateDir.resolve("m")), FeatureSpec.load());
    v2Holder.swapChampion(v2Model);
    Run v2 = run(cases, v2Holder, stateDir.resolve("b"));
    assertThat(v1.decisions()).anyMatch(d -> age(d, DBT_AGE) > 14.0); // the fixture can tell
    assertThat(v1.decisions()).allMatch(d -> d.get("feature_spec_version").asString().equals("v1"));
    for (int i = 0; i < cases.size(); i++) {
      JsonNode a = v1.decisions().get(i);
      JsonNode b = v2.decisions().get(i);
      assertThat(b.get("feature_spec_version").asString()).isEqualTo("v2");
      assertThat(ScorerTopologyTest.schema("decision").validate(b)).isEmpty();
      assertThat(age(b, DBT_AGE)).isEqualTo(Math.min(age(a, DBT_AGE), 14.0));
      assertThat(age(b, CDT_AGE)).isEqualTo(Math.min(age(a, CDT_AGE), 14.0));
      assertThat(b.get("score").asDouble()).isEqualTo(v2Model.calibrated(v2Model.raw(capped(a))));
      assertThat(b.get("rules_fired")).isEqualTo(a.get("rules_fired")); // rules read v1's vector
    }
    v1Holder.close();
    v2Holder.close();
  }

  @Test
  void aV2ShadowScoresItsOwnVectorBesideAV1Champion() throws Exception {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL); // ages reach 90 days
    ModelHolder plain = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1));
    plain.swapChampion(LoadedModel.load(TEST_MODEL, FeatureSpec.load()));
    Run without = run(cases, plain, stateDir.resolve("a"));
    ModelHolder holder = new ModelHolder(new SimpleMeterRegistry(), Duration.ofSeconds(1));
    holder.swapChampion(LoadedModel.load(TEST_MODEL, FeatureSpec.load()));
    LoadedModel shadow = LoadedModel.load(asSpec("v2", stateDir.resolve("m")), FeatureSpec.load());
    holder.setShadow(shadow);
    Run with = run(cases, holder, stateDir.resolve("b"));
    assertThat(with.decisions()).isEqualTo(without.decisions());
    for (int i = 0; i < cases.size(); i++) {
      assertThat(with.shadow().get(i).get("score").asDouble())
          .isEqualTo(shadow.calibrated(shadow.raw(capped(with.decisions().get(i)))));
    }
    plain.close();
    holder.close();
  }
}
