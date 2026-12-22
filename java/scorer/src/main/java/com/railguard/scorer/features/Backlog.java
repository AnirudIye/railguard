package com.railguard.scorer.features;

import com.railguard.scorer.config.ScorerProperties;
import java.time.Duration;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.OffsetSpec;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.common.TopicPartition;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Until when the scorer has read what was in its own topics. A hop asks before it gives up on a
 * task that sends nothing (ADR-018): while something older is unread, that task may be behind,
 * starting or moving, not quiet. The answer comes from the broker, because the task may run on
 * another instance.
 */
public final class Backlog implements AutoCloseable {

  private static final Logger LOG = LoggerFactory.getLogger(Backlog.class);

  /**
   * It takes three looks to answer for a new record. With a broker on the same machine they fit in
   * the 100 ms grace, so a task that really is quiet costs nothing extra.
   */
  private static final long LOOK_MS = 20;

  private final Admin admin;
  private final String group;
  private final List<String> topics;
  private final ScheduledExecutorService looks =
      Executors.newSingleThreadScheduledExecutor(
          Thread.ofPlatform().daemon().name("backlog").factory());

  /** Where each partition began: nothing before that is left to read, whatever is committed. */
  private Map<TopicPartition, Long> starts;

  /** Each partition's end at markedAt, with what isn't committed yet. */
  private Map<TopicPartition, Long> mark = Map.of();

  private long markedAt = Long.MIN_VALUE;
  private long passedAt = Long.MIN_VALUE;
  private volatile long readUntil = Long.MIN_VALUE;
  private volatile boolean asked;
  private boolean failing;

  public Backlog(ScorerProperties props) {
    this.admin = Admin.create(Map.of("bootstrap.servers", props.kafka().bootstrapServers()));
    this.group = props.streams().applicationId();
    this.topics = List.of(props.topics().inbound(), props.topics().hop1(), props.topics().hop2());
    var unused = looks.scheduleWithFixedDelay(this::look, 0, LOOK_MS, TimeUnit.MILLISECONDS);
  }

  /**
   * Everything that had reached the topics by this wall-clock time has been read, and so has what
   * those tasks sent on at once.
   */
  public long readUntil() {
    asked = true;
    return readUntil;
  }

  private void look() {
    if (!asked) {
      return; // nothing waits, so an idle scorer leaves the broker alone
    }
    asked = false;
    try {
      if (starts == null) {
        starts = offsets(partitions(), OffsetSpec.earliest());
      }
      Map<TopicPartition, OffsetAndMetadata> read =
          admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get();
      if (mark.entrySet().stream().allMatch(e -> offset(read, e.getKey()) >= e.getValue())) {
        long now = System.currentTimeMillis();
        mark = offsets(starts.keySet(), OffsetSpec.latest());
        readUntil = passedAt; // what was sent on while this mark was read is in the next one
        passedAt = markedAt;
        markedAt = now;
      }
      failing = false;
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
    } catch (Throwable e) { // anything that got out would end the looks without a word
      if (!failing) {
        LOG.warn("can't see what is unread, so hops wait longer for tasks that send nothing", e);
      }
      failing = true;
    }
  }

  private long offset(Map<TopicPartition, OffsetAndMetadata> read, TopicPartition partition) {
    OffsetAndMetadata committed = read.get(partition);
    return Math.max(starts.get(partition), committed == null ? 0 : committed.offset());
  }

  private Collection<TopicPartition> partitions() throws ExecutionException, InterruptedException {
    return admin.describeTopics(topics).allTopicNames().get().values().stream()
        .flatMap(t -> t.partitions().stream().map(p -> new TopicPartition(t.name(), p.partition())))
        .toList();
  }

  private Map<TopicPartition, Long> offsets(Collection<TopicPartition> partitions, OffsetSpec spec)
      throws ExecutionException, InterruptedException {
    return admin
        .listOffsets(partitions.stream().collect(Collectors.toMap(Function.identity(), p -> spec)))
        .all()
        .get()
        .entrySet()
        .stream()
        .collect(Collectors.toMap(Map.Entry::getKey, e -> e.getValue().offset()));
  }

  @Override
  public void close() {
    looks.shutdownNow();
    admin.close(Duration.ZERO); // nothing to finish, and the broker may already be gone
  }
}
