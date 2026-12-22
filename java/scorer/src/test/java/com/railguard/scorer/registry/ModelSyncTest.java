package com.railguard.scorer.registry;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.within;
import static org.awaitility.Awaitility.await;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.features.FeatureSpec;
import com.railguard.scorer.model.LoadedModel;
import com.railguard.scorer.model.ModelHolder;
import com.railguard.scorer.model.ModelMeta;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/** The two slots follow a fake registry-api, whatever the event order or failure (plan D4). */
class ModelSyncTest {

  private static final JsonMapper JSON = JsonMapper.builder().build();
  private static final byte[] ONNX = read("model.onnx");
  private static final byte[] META = read("model_meta.json");
  private static final String SHA = sha256(ONNX);

  private final SimpleMeterRegistry meters = new SimpleMeterRegistry();
  private final ModelHolder holder = new ModelHolder(meters, Duration.ofMillis(200));
  private final RecordingVerifier verifier = new RecordingVerifier(meters);
  private final FakeRegistry registry = new FakeRegistry();
  private ModelSync sync = sync(false, Duration.ofSeconds(30));
  private final Deployment v1 = deployment(1);
  private final Deployment v2 = deployment(2);

  @AfterEach
  void close() {
    sync.close();
    holder.close();
  }

  private ModelSync sync(boolean requireModel, Duration retry) {
    return new ModelSync(
        registry,
        verifier,
        holder,
        new ScorerProperties.Model(
            Duration.ofMillis(200), requireModel, retry, 6, Duration.ofMillis(10)));
  }

  private static Deployment deployment(int version) {
    return new Deployment("fraud_gbm", version, "DEPLOYED", SHA);
  }

  private double rulesOnly() {
    return meters.get("railguard_rules_only").gauge().value();
  }

  private double refused(String reason) {
    return meters.counter("railguard_model_refused_total", "reason", reason).count();
  }

  @ParameterizedTest
  @ValueSource(booleans = {true, false})
  void promotesTheShadowWithEventsInEitherOrder(boolean championFirst) throws Exception {
    registry.champion(v1).shadow(v2);
    sync.syncNow();
    LoadedModel old = holder.champion().orElseThrow();
    float[] golden = golden();
    double expected = holder.shadow().orElseThrow().raw(golden);
    if (championFirst) {
      registry.champion(v2);
      sync.syncNow();
      assertThat(holder.shadow())
          .containsSame(holder.champion().orElseThrow()); // one v2, two slots
      registry.shadow(null);
      sync.syncNow();
    } else {
      registry.shadow(null).champion(v2);
      sync.syncNow();
    }
    Thread.sleep(500); // past the drain
    assertThat(holder.champion()).get().extracting(m -> m.meta().version()).isEqualTo(2);
    assertThat(holder.champion().get().raw(golden)).isCloseTo(expected, within(1e-6)); // still open
    assertThat(holder.shadow()).isEmpty();
    assertThat(verifier.loads(2)).isEqualTo(1);
    assertThat(old.isClosed()).isTrue();
  }

  @Test
  void keepsTheChampionWhileTheRegistryIsDown() throws Exception {
    registry.champion(v1).shadow(v2);
    sync.syncNow();
    LoadedModel champion = holder.champion().orElseThrow();
    LoadedModel shadow = holder.shadow().orElseThrow();
    registry.down = true;
    sync.syncNow();
    assertThat(holder.champion()).containsSame(champion);
    assertThat(holder.shadow()).containsSame(shadow);
    // Down halfway through a sync: v3 loads, v4 can't be fetched, and neither slot moves.
    registry.down = false;
    registry.champion(deployment(3)).shadow(deployment(4)).unavailable.add(4);
    sync.syncNow();
    assertThat(holder.champion()).containsSame(champion);
    assertThat(holder.shadow()).containsSame(shadow);
    assertThat(verifier.loaded(3)).hasSize(1).allMatch(LoadedModel::isClosed); // not leaked
    // A bug halfway through a sync: the same, logged as an error.
    registry.unavailable.clear();
    registry.broken.add(4);
    sync.syncNow();
    assertThat(holder.champion()).containsSame(champion);
    assertThat(holder.shadow()).containsSame(shadow);
    assertThat(verifier.loaded(3)).hasSize(2).allMatch(LoadedModel::isClosed);
    assertThat(rulesOnly()).isZero();
  }

  @Test
  void refusedChampionLeavesTheCurrentOneServing() {
    registry.champion(v1);
    sync.syncNow();
    LoadedModel champion = holder.champion().orElseThrow();
    registry.champion(v2).tampered.add(2);
    sync.syncNow();
    assertThat(holder.champion()).containsSame(champion);
    assertThat(refused("sha256")).isEqualTo(1);
    assertThat(rulesOnly()).isZero();
    // Wanted in both slots, it is still tried and counted once per sync.
    registry.shadow(v2);
    sync.syncNow();
    assertThat(refused("sha256")).isEqualTo(2);
    assertThat(verifier.loads(2)).isEqualTo(2);
    assertThat(holder.champion()).containsSame(champion);
    assertThat(holder.shadow()).isEmpty();
  }

  /** The inventory has ended the shadow it replaces, so that one mustn't score on. */
  @Test
  void refusedShadowEmptiesItsSlot() throws Exception {
    registry.champion(v1).shadow(v2);
    sync.syncNow();
    LoadedModel champion = holder.champion().orElseThrow();
    LoadedModel old = holder.shadow().orElseThrow();
    registry.shadow(deployment(3)).tampered.add(3);
    sync.syncNow();
    assertThat(holder.shadow()).isEmpty();
    assertThat(holder.champion()).containsSame(champion);
    assertThat(refused("sha256")).isEqualTo(1);
    await().atMost(Duration.ofSeconds(5)).until(old::isClosed);
    registry.tampered.clear(); // repaired: the next sync takes it
    sync.syncNow();
    assertThat(holder.shadow()).get().extracting(m -> m.meta().version()).isEqualTo(3);
  }

  @Test
  void retiringTheChampionMeansRulesOnly() {
    registry.champion(v1);
    sync.syncNow();
    assertThat(rulesOnly()).isZero();
    registry.champion(null);
    sync.syncNow();
    assertThat(holder.champion()).isEmpty();
    assertThat(rulesOnly()).isEqualTo(1);
  }

  @Test
  void startsRulesOnlyAfterFiveFailedRetriesAndRecovers() throws Exception { // spec 9.4
    sync = sync(false, Duration.ofMillis(500));
    registry.down = true;
    long start = System.nanoTime();
    sync.start();
    assertThat(Duration.ofNanos(System.nanoTime() - start))
        .isGreaterThanOrEqualTo(Duration.ofMillis(10 + 20 + 40 + 80 + 160)); // doubling backoff
    assertThat(registry.championCalls).hasValue(1 + 5);
    assertThat(rulesOnly()).isEqualTo(1);
    registry.champion(v1).down = false;
    await().atMost(Duration.ofSeconds(5)).until(() -> holder.champion().isPresent());
    assertThat(rulesOnly()).isZero();
  }

  @Test
  void requireModelRefusesToStartWithoutAChampion() throws Exception {
    sync = sync(true, Duration.ofSeconds(30));
    assertThatThrownBy(sync::start).isInstanceOf(IllegalStateException.class); // none deployed
    registry.champion(v1).down = true;
    assertThatThrownBy(sync::start).isInstanceOf(IllegalStateException.class); // registry down
    registry.down = false;
    sync.start();
    assertThat(holder.champion()).isPresent();
  }

  @Test
  void aBugAtStartupMeansRulesOnlyOrARefusalWithRequireModel() throws Exception {
    registry.champion(v1).broken.add(1);
    sync.start();
    assertThat(rulesOnly()).isEqualTo(1);
    sync.close();
    sync = sync(true, Duration.ofSeconds(30));
    assertThatThrownBy(sync::start)
        .isInstanceOf(IllegalStateException.class)
        .hasMessageContaining("require-model");
  }

  private static float[] golden() {
    ModelMeta meta = JSON.readValue(META, ModelMeta.class);
    var features = meta.goldenVectors().get(0).features();
    float[] out = new float[features.size()];
    for (int i = 0; i < out.length; i++) {
      out[i] = features.get(i).floatValue();
    }
    return out;
  }

  private static byte[] read(String file) {
    try {
      return Files.readAllBytes(Path.of("build/test-model").resolve(file));
    } catch (IOException e) {
      throw new UncheckedIOException(e);
    }
  }

  private static String sha256(byte[] bytes) {
    try {
      return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
    } catch (NoSuchAlgorithmException e) {
      throw new IllegalStateException(e);
    }
  }

  /** registry-api as a test sets it: each slot, whether it answers, and which bytes are bad. */
  private static final class FakeRegistry extends RegistryClient {

    private volatile Deployment champion;
    private volatile Deployment shadow;
    volatile boolean down;
    final Set<Integer> tampered = ConcurrentHashMap.newKeySet();
    final Set<Integer> unavailable = ConcurrentHashMap.newKeySet();
    final Set<Integer> broken = ConcurrentHashMap.newKeySet();
    final AtomicInteger championCalls = new AtomicInteger();

    FakeRegistry() {
      super(URI.create("http://unused.invalid"), "fraud_gbm", Duration.ofSeconds(1));
    }

    FakeRegistry champion(Deployment d) {
      champion = d;
      return this;
    }

    FakeRegistry shadow(Deployment d) {
      shadow = d;
      return this;
    }

    @Override
    public Optional<Deployment> champion() throws RegistryUnavailableException {
      championCalls.incrementAndGet();
      answer();
      return Optional.ofNullable(champion);
    }

    @Override
    public Optional<Deployment> shadow() throws RegistryUnavailableException {
      answer();
      return Optional.ofNullable(shadow);
    }

    @Override
    public VersionMeta meta(int version) throws RegistryUnavailableException {
      answer();
      ObjectNode meta = (ObjectNode) JSON.readTree(META);
      meta.put("version", version);
      return new VersionMeta("fraud_gbm", version, "DEPLOYED", SHA, JSON.writeValueAsBytes(meta));
    }

    @Override
    public byte[] artifact(int version) throws RegistryUnavailableException {
      answer();
      if (unavailable.contains(version)) {
        throw new RegistryUnavailableException("404 for v" + version);
      }
      if (broken.contains(version)) {
        throw new UnsupportedOperationException("a bug fetching v" + version);
      }
      byte[] bytes = ONNX.clone();
      if (tampered.contains(version)) {
        bytes[bytes.length / 2] ^= 1;
      }
      return bytes;
    }

    private void answer() throws RegistryUnavailableException {
      if (down) {
        throw new RegistryUnavailableException("registry-api is down");
      }
    }
  }

  /** The real gate, counting its calls per version and keeping every model it returns. */
  private static final class RecordingVerifier extends ArtifactVerifier {

    private final Map<Integer, AtomicInteger> calls = new ConcurrentHashMap<>();
    private final List<LoadedModel> loaded = new CopyOnWriteArrayList<>();

    RecordingVerifier(MeterRegistry meters) {
      super(FeatureSpec.load(), meters);
    }

    int loads(int version) {
      AtomicInteger n = calls.get(version);
      return n == null ? 0 : n.get();
    }

    List<LoadedModel> loaded(int version) {
      return loaded.stream().filter(m -> m.meta().version() == version).toList();
    }

    @Override
    public LoadedModel verify(Deployment d, VersionMeta m, byte[] onnx)
        throws ModelRefusedException {
      calls.computeIfAbsent(d.version(), v -> new AtomicInteger()).incrementAndGet();
      LoadedModel model = super.verify(d, m, onnx);
      loaded.add(model);
      return model;
    }
  }
}
