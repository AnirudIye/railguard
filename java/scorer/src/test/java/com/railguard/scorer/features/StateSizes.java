package com.railguard.scorer.features;

import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.stream.Stream;
import org.apache.kafka.common.utils.Bytes;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.state.KeyValueIterator;
import org.apache.kafka.streams.state.KeyValueStore;

/** Feature state size after a run (spec 9.3: measure the store size per account and log it). */
public record StateSizes(int accounts, long totalBytes, int maxValueBytes, long bytesPerAccount) {

  public static StateSizes measure(TopologyTestDriver driver) {
    List<String> stores =
        Stream.concat(
                CreditorFeatureProcessor.STORES.stream(), DebtorFeatureProcessor.STORES.stream())
            .toList();
    Set<String> accounts = new HashSet<>();
    long total = 0;
    int max = 0;
    for (String name : stores) {
      KeyValueStore<Bytes, byte[]> store = driver.getKeyValueStore(name);
      try (KeyValueIterator<Bytes, byte[]> it = store.all()) {
        while (it.hasNext()) {
          KeyValue<Bytes, byte[]> kv = it.next();
          total += kv.key.get().length + kv.value.length;
          max = Math.max(max, kv.value.length);
          if (name.endsWith("-accounts")) {
            accounts.add(new String(kv.key.get(), java.nio.charset.StandardCharsets.UTF_8));
          }
        }
      }
    }
    return new StateSizes(
        accounts.size(), total, max, accounts.isEmpty() ? 0 : total / accounts.size());
  }
}
