package com.railguard.scorer.registry;

/** The verifier refused a model; {@code reason} is the metric label. */
public final class ModelRefusedException extends Exception {

  private final String reason;

  public ModelRefusedException(String reason, String detail) {
    super(reason + ": " + detail);
    this.reason = reason;
  }

  public String reason() {
    return reason;
  }
}
