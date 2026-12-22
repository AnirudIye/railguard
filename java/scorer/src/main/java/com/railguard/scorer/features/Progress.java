package com.railguard.scorer.features;

import java.util.Optional;
import java.util.Set;
import java.util.stream.Collectors;
import java.util.stream.IntStream;
import org.apache.kafka.streams.processor.StreamPartitioner;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;

/**
 * One task's reports to the next hop of how far it has got (ADR-018). A report follows everything
 * the task sent before it, in every partition, so once all tasks have reported a time, the hop's
 * {@link ReorderBuffer} holds every record from before it and needn't wait for more.
 */
public final class Progress {

  /** Sends a report to every partition of the hop's topic, and every other record by its key. */
  public static final class Partitioner implements StreamPartitioner<String, HopMessage> {

    /** 0 until the first record. A hop's topic has a partition for each task that writes to it. */
    private volatile int partitions;

    @Override
    @SuppressWarnings("removal") // Kafka 4.4 still leaves this overload the abstract one
    public Optional<Set<Integer>> partitions(
        String topic, String key, HopMessage value, int partitions) {
      this.partitions = partitions;
      return value.kind() == HopMessage.Kind.PROGRESS
          ? Optional.of(IntStream.range(0, partitions).boxed().collect(Collectors.toSet()))
          : Optional.empty();
    }
  }

  private final ProcessorContext<String, HopMessage> context;
  private final Partitioner partitioner;
  private long reported = Long.MIN_VALUE;

  public Progress(ProcessorContext<String, HopMessage> context, Partitioner partitioner) {
    this.context = context;
    this.partitioner = partitioner;
  }

  /** Says that whatever this task sends from now on is at or after eventMs, if that's news. */
  public void report(long eventMs) {
    int tasks = partitioner.partitions;
    if (eventMs == reported || tasks == 0) {
      return;
    }
    int task = context.taskId().partition();
    if (task >= tasks) { // the hop would count too few senders and release records too soon
      throw new IllegalStateException(
          "Task %d writes to a hop topic with only %d partitions, but it needs one for each task"
              .formatted(task, tasks));
    }
    context.forward(new Record<>(task + "/" + tasks, HopMessage.progress(eventMs), eventMs));
    reported = eventMs;
  }
}
