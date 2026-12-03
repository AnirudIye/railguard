package com.railguard.scorer.features;

import com.railguard.scorer.ingest.PaymentEvent;

/** A payment with all 25 features, ready to score. */
public record FeaturedPayment(PaymentEvent event, FeatureVector features) {}
