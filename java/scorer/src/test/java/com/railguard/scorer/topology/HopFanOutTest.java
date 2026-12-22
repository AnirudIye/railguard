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
import java.util.List;
import java.util.Properties;
import java.util.Set;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.processor.TaskId;
import org.apache.kafka.streams.processor.api.MockProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** What the fan-out sends to each hop, and how it tells them how far it has got (ADR-018). */
class HopFanOutTest {

  /** The report that only says a task has started. */
  private static final long STARTED = Long.MIN_VALUE;

  private final Progress.Partitioner toHop1 = new Progress.Partitioner();
  private final HopFanOut fanOut = new HopFanOut(new ScorerProperties.Reorder(100, 10), toHop1);
  private MockProcessorContext<String, HopMessage> context;
  private PaymentEvent payment;
  @TempDir Path stateDir;

  /** Starts the task of one inbound partition, with hop 1's topic at hopPartitions. */
  private void start(int partition, int hopPartitions) {
    Properties config = new Properties();
    config.put(StreamsConfig.APPLICATION_ID_CONFIG, "fan-out");
    config.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
    context = new MockProcessorContext<>(config, new TaskId(0, partition), stateDir.toFile());
    toHop1.partitions("scorer.hop1.v1", "k", HopMessage.progress(0), hopPartitions);
    context.setCurrentSystemTimeMs(0);
    fanOut.init(context);
  }

  @BeforeEach
  void readAPayment() throws IOException {
    payment =
        ((IngestResult.Ok)
                IngestService.fromClasspath().ingest(ScorerTopologyTest.sample("valid-01.xml")))
            .event();
  }

  private void send() {
    fanOut.process(new Record<>("k", payment, 0));
  }

  /** Runs every tick that is still scheduled and returns the times they reported. */
  private List<Long> tick() {
    context.resetForwards();
    context.scheduledPunctuators().stream()
        .filter(p -> !p.cancelled())
        .forEach(p -> p.getPunctuator().punctuate(0));
    return context.forwarded().stream()
        .map(f -> (HopMessage) f.record().value())
        .filter(m -> m.kind() == HopMessage.Kind.PROGRESS)
        .map(HopMessage::eventMs)
        .toList();
  }

  private List<String> sentTo(String hop) {
    return context.forwarded(hop).stream()
        .map(f -> f.record().key() + " " + ((HopMessage) f.record().value()).kind())
        .toList();
  }

  /** Hop 2 can't tell from outside which payments hop 1 still has, so it's told what to expect. */
  @Test
  void hop2HearsOfEachPaymentWhenHop1GetsIt() {
    start(0, 1);
    send();
    String from = payment.debtorAccount();
    String to = payment.creditorAccount();
    assertThat(sentTo("to-hop1")).containsExactly(to + " PAYMENT", from + " OUTFLOW");
    assertThat(sentTo("to-hop2")).containsExactly(from + " EXPECTED", to + " INFLOW");
    tick();
    assertThat(sentTo("to-hop1")).hasSize(2).isEqualTo(sentTo("to-hop2")); // the same two reports
  }

  @Test
  void itReportsItsStartAndThenOnlyNews() {
    start(0, 1);
    assertThat(tick()).containsExactly(STARTED);
    assertThat(tick()).isEmpty();
    send();
    assertThat(tick()).containsExactly(HopMessage.payment(payment).eventMs());
    assertThat(tick()).isEmpty();
  }

  /**
   * After a failed commit Kafka Streams closes the processor and calls init on it again, and goes
   * back to the last offset, so what was sent since then is sent again: the old report no longer
   * holds. It never drops the ticks from before.
   */
  @Test
  void aRevivedTaskReportsOnlyItsStartUntilItHasSentAgain() {
    long sent = HopMessage.payment(payment).eventMs();
    start(0, 1);
    send();
    assertThat(tick()).containsExactly(STARTED, sent);
    fanOut.close();
    fanOut.init(context);
    assertThat(tick()).containsExactly(STARTED);
    send();
    assertThat(tick()).containsExactly(sent);
  }

  /** A hop task that never heard from this one would wait out the grace for every payment. */
  @Test
  void aReportGoesToEveryPartitionAndOtherRecordsByTheirKey() {
    HopMessage outflow = HopMessage.outflow(payment);
    assertThat(toHop1.partitions("scorer.hop1.v1", "0/3", HopMessage.progress(5), 3))
        .contains(Set.of(0, 1, 2));
    assertThat(toHop1.partitions("scorer.hop1.v1", "k", outflow, 3)).isEmpty();
  }

  /** Hop 1 would count too few senders, and release payments that others are still sending. */
  @Test
  void aHopTopicWithFewerPartitionsStopsTheScorer() {
    start(6, 6);
    send();
    assertThatThrownBy(this::tick).isInstanceOf(IllegalStateException.class);
  }
}
