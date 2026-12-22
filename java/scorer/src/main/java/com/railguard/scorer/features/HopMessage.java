package com.railguard.scorer.features;

import com.railguard.scorer.ingest.PaymentEvent;
import java.util.Arrays;
import java.util.List;
import org.apache.kafka.common.serialization.Serde;
import org.apache.kafka.common.serialization.Serdes;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;
import tools.jackson.databind.json.JsonMapper;

/**
 * What travels between the scorer's hops (M4 plan D1). A PAYMENT carries the event (and, after hop
 * 1, the creditor features). OUTFLOW and INFLOW are activity records: one account's payment out or
 * in, so that each hop sees all of an account's payments under that account's key. PROGRESS carries
 * only an event time: its sender, named by the record's key, has sent everything before it.
 */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public record HopMessage(
    Kind kind,
    PaymentEvent payment,
    List<Double> creditorFeatures,
    String account,
    String counterparty,
    long eventMs,
    String uetr,
    long cents) {

  /** A payment to score, one account's activity, or how far the sender has got. */
  public enum Kind {
    PAYMENT,
    OUTFLOW,
    INFLOW,
    PROGRESS
  }

  private static final JsonMapper JSON = JsonMapper.builder().build();
  public static final Serde<HopMessage> SERDE =
      Serdes.serdeFrom(
          (topic, m) -> JSON.writeValueAsBytes(m),
          (topic, bytes) -> JSON.readValue(bytes, HopMessage.class));

  public static HopMessage payment(PaymentEvent e) {
    return new HopMessage(
        Kind.PAYMENT,
        e,
        null,
        e.creditorAccount(),
        e.debtorAccount(),
        PaymentFeatures.eventMs(e),
        e.uetr(),
        e.amountCents());
  }

  /** The debtor's payment out, for the debtor's state at hop 1. */
  public static HopMessage outflow(PaymentEvent e) {
    return new HopMessage(
        Kind.OUTFLOW,
        null,
        null,
        e.debtorAccount(),
        e.creditorAccount(),
        PaymentFeatures.eventMs(e),
        e.uetr(),
        e.amountCents());
  }

  /** The creditor's payment in, for the creditor's state at hop 2. */
  public static HopMessage inflow(PaymentEvent e) {
    return new HopMessage(
        Kind.INFLOW,
        null,
        null,
        e.creditorAccount(),
        e.debtorAccount(),
        PaymentFeatures.eventMs(e),
        e.uetr(),
        e.amountCents());
  }

  /**
   * Whatever the sender sends from now on is at or after eventMs. The minimum says only that it has
   * started (see {@link Progress}).
   */
  public static HopMessage progress(long eventMs) {
    return new HopMessage(Kind.PROGRESS, null, null, null, null, eventMs, null, 0);
  }

  public HopMessage withCreditorFeatures(double[] features) {
    return new HopMessage(
        kind,
        payment,
        Arrays.stream(features).boxed().toList(),
        account,
        counterparty,
        eventMs,
        uetr,
        cents);
  }
}
