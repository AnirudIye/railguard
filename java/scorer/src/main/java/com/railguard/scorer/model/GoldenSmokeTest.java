package com.railguard.scorer.model;

import java.util.ArrayList;
import java.util.List;

/**
 * Every golden vector in model_meta.json through the loaded model (spec 8.8): onnxruntime's raw
 * score within 1e-5 (PAR-002's limit) and the calibration of the golden raw score within 1e-12.
 */
public final class GoldenSmokeTest {

  private GoldenSmokeTest() {}

  /** The failures, one line each; empty when the model may serve. */
  public static List<String> run(LoadedModel model) {
    List<String> failures = new ArrayList<>();
    for (ModelMeta.Golden g : model.meta().goldenVectors()) {
      float[] x = new float[g.features().size()];
      for (int i = 0; i < x.length; i++) {
        x[i] = g.features().get(i).floatValue();
      }
      double raw = model.raw(x);
      if (Math.abs(raw - g.raw()) > 1e-5) {
        failures.add("golden " + g.uetr() + " raw " + raw + " against " + g.raw());
      }
      double calibrated = model.calibrated(g.raw());
      if (Math.abs(calibrated - g.calibrated()) > 1e-12) {
        failures.add(
            "golden " + g.uetr() + " calibrated " + calibrated + " against " + g.calibrated());
      }
    }
    return failures;
  }
}
