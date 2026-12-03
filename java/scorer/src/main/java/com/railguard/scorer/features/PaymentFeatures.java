package com.railguard.scorer.features;

import com.railguard.scorer.ingest.PaymentEvent;
import java.time.Instant;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Features 0 to 5, from the payment alone (spec 8.1). Each formula copies rg_features.reference
 * literally, so the results match it exactly (or within 1e-9 for amount_log, where libm may round
 * one ulp apart).
 */
public final class PaymentFeatures {

  private static final Pattern TOKEN = Pattern.compile("[A-Z0-9]+");

  private PaymentFeatures() {}

  public static long eventMs(PaymentEvent event) {
    return Instant.parse(event.createdAt()).toEpochMilli();
  }

  public static double[] compute(PaymentEvent event, FeatureSpec spec) {
    long cents = event.amountCents();
    int hour = Instant.ofEpochMilli(eventMs(event)).atZone(spec.zone()).getHour();
    return new double[] {
      Math.log1p(cents / 100.0),
      cents % 10_000 == 0 ? 1 : 0,
      hour,
      hour <= 5 ? 1 : 0,
      event.debtorAgent().equals(event.creditorAgent()) ? 0 : 1,
      hasKeyword(event.remittanceText(), spec) ? 1 : 0,
    };
  }

  private static boolean hasKeyword(String text, FeatureSpec spec) {
    if (text == null) {
      return false;
    }
    // The tokens between runs of anything outside A-Z and 0-9, as the reference splits them.
    Matcher tokens = TOKEN.matcher(text.toUpperCase(Locale.ROOT));
    while (tokens.find()) {
      if (spec.remitKeywords().contains(tokens.group())) {
        return true;
      }
    }
    return false;
  }
}
