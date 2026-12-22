package com.railguard.scorer.model;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import java.util.List;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/** The parts of model_meta.json (spec 8.8) the scorer serves the model with. */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
@JsonIgnoreProperties(ignoreUnknown = true)
public record ModelMeta(
    String modelName,
    Integer version,
    String featureSpecVersion,
    List<String> featureNames,
    Table calibration,
    Double tHold,
    Double tBlock,
    List<ReasonRef> reasonReference,
    String onnxSha256,
    List<Golden> goldenVectors) {

  /** The isotonic calibration table: raw scores and the calibrated scores at them. */
  public record Table(List<Double> thresholds, List<Double> values) {}

  /**
   * One feature's reference (spec 9.5). Reason codes read p50 alone; bench draws from p01 to p99.
   */
  @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
  public record ReasonRef(
      String name,
      Double p01,
      Double p50,
      Double p99,
      double importance,
      String reasonCode,
      String direction) {}

  /** A golden vector: float32 features and the raw and calibrated scores training computed. */
  public record Golden(String uetr, List<Double> features, double raw, double calibrated) {}
}
