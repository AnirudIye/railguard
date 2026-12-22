package com.railguard.scorer.topology;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.railguard.scorer.config.ScorerProperties;
import com.railguard.scorer.features.HopMessage;
import com.railguard.scorer.features.Progress;
import com.railguard.scorer.ingest.IngestResult;
import com.railguard.scorer.ingest.IngestService;
import com.railguard.scorer.ingest.PaymentEvent;
import java.io.IOException;
import java.nio.file.Path;
import java.util.Properties;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.processor.TaskId;
import org.apache.kafka.streams.processor.api.MockProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** What the fan-out tells hop 1 about how far it has got (ADR-018). */
class HopFanOutTest {

  private final Progress.Partitioner toHop1 = new Progress.Partitioner();
  private final HopFanOut fanOut = new HopFanOut(new ScorerProperties.Reorder(100, 10), toHop1);
  private MockProcessorContext<String, HopMessage> context;
  @TempDir Path stateDir;

  /** Starts the task of one inbound partition, with hop 1's topic at hopPartitions. */
  private void start(int partition, int hopPartitions) {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "fan-out");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    context = new MockProcessorContext<>(config, new TaskId(0, partition), stateDir.toFile());
    toHop1.partitions("scorer.hop1.v1", "k", HopMessage.progress(0), hopPartitions);
    fanOut.init(context);
  }

  private void send() throws IOException {
    PaymentEvent payment =
        ((IngestResult.Ok)
                IngestService.fromClasspath().ingest(ScorerTopologyTest.sample("valid-01.xml")))
            .event();
    fanOut.process(new Record<>("k", payment, 0));
  }

  /** Runs the newest tick and returns how many reports it sent. */
  private long tick() {
    context.resetForwards();
    context
        .scheduledPunctuators()
        .get(context.scheduledPunctuators().size() - 1)
        .getPunctuator()
        .punctuate(0);
    return context.forwarded().stream()
        .filter(f -> ((HopMessage) f.record().value()).kind() == HopMessage.Kind.PROGRESS)
        .count();
  }

  @Test
  void itReportsOnlyNews() throws IOException {
    start(0, 1);
    assertThat(tick()).isZero(); // nothing sent yet
    send();
    assertThat(tick()).isEqualTo(1);
    assertThat(tick()).isZero();
  }

  /**
   * After a failed commit Kafka Streams calls init again on the same processor and goes back to the
   * last offset, so what was sent since then is sent again: the old report no longer holds.
   */
  @Test
  void aRevivedTaskReportsNothingUntilItHasSentAgain() throws IOException {
    start(0, 1);
    send();
    fanOut.init(context);
    assertThat(tick()).isZero();
    send();
    assertThat(tick()).isEqualTo(1);
  }

  /** Hop 1 would count too few senders, and release payments that others are still sending. */
  @Test
  void aHopTopicWithFewerPartitionsStopsTheScorer() throws IOException {
    start(6, 6);
    send();
    assertThatThrownBy(this::tick).isInstanceOf(IllegalStateException.class);
  }
}
