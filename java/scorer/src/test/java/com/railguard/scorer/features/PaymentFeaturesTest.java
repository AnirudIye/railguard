package com.railguard.scorer.features;

import static org.assertj.core.api.Assertions.assertThat;

import com.railguard.scorer.ingest.PaymentEvent;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;

/** Features 0 to 5, computed from the payment alone (spec 8.1). */
class PaymentFeaturesTest {

  private static final FeatureSpec SPEC = FeatureSpec.load();

  static PaymentEvent payment(String createdAt, long cents, String remit, String creditorAgent) {
    return new PaymentEvent(
        "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f",
        "M",
        "E",
        "I",
        "T",
        createdAt,
        cents,
        "CAD",
        "CA-905-000000012345",
        "905",
        "SIM PERSON 1",
        "CA-" + creditorAgent + "-000000067890",
        creditorAgent,
        "SIM MERCHANT 2",
        remit);
  }

  private static double[] of(PaymentEvent e) {
    return PaymentFeatures.compute(e, SPEC);
  }

  @Test
  void hourFollowsTorontoAcrossBothDaylightSavingChanges() {
    assertThat(of(payment("2027-03-14T06:59:59.999Z", 100, null, "905"))[2]).isEqualTo(1.0);
    assertThat(of(payment("2027-03-14T07:00:00.000Z", 100, null, "905"))[2]).isEqualTo(3.0);
    assertThat(of(payment("2027-11-07T05:59:59.999Z", 100, null, "905"))[2]).isEqualTo(1.0);
    assertThat(of(payment("2027-11-07T06:00:00.000Z", 100, null, "905"))[2]).isEqualTo(1.0);
    assertThat(of(payment("2027-01-04T10:59:59.999Z", 100, null, "905"))[3]).isEqualTo(1.0);
    assertThat(of(payment("2027-01-04T11:00:00.000Z", 100, null, "905"))[3]).isEqualTo(0.0);
  }

  @Test
  void remittanceKeywordsAreWholeTokensAfterUpperCasing() {
    assertThat(of(payment("2027-01-04T12:00:00.000Z", 100, "SAFEWAY 12", "905"))[5]).isZero();
    assertThat(of(payment("2027-01-04T12:00:00.000Z", 100, "SAFE-ACCOUNT", "905"))[5]).isOne();
    assertThat(of(payment("2027-01-04T12:00:00.000Z", 100, "straße safe", "905"))[5]).isOne();
    assertThat(of(payment("2027-01-04T12:00:00.000Z", 100, "ﬁnance urgent", "905"))[5]).isOne();
    assertThat(of(payment("2027-01-04T12:00:00.000Z", 100, null, "905"))[5]).isZero();
  }

  @Test
  void amountRoundnessAndInstitutions() {
    double[] f = of(payment("2027-01-04T12:00:00.000Z", 10_000, null, "911"));
    assertThat(f[0]).isEqualTo(Math.log1p(100.0));
    assertThat(f[1]).isOne();
    assertThat(f[4]).isOne();
    double[] g = of(payment("2027-01-04T12:00:00.000Z", 10_001, null, "905"));
    assertThat(g[1]).isZero();
    assertThat(g[4]).isZero();
  }

  @Test
  void smallFixturePaymentFeaturesMatchTheReference() throws IOException {
    List<ParityFixture.Case> cases = ParityFixture.load(ParityFixture.SMALL);
    List<double[]> actual = new ArrayList<>();
    for (ParityFixture.Case c : cases) {
      double[] row = new double[25];
      System.arraycopy(PaymentFeatures.compute(c.event(), SPEC), 0, row, 0, 6);
      actual.add(row);
    }
    ParityFixture.Report report =
        ParityFixture.compare(SPEC, cases, actual, new int[] {0, 1, 2, 3, 4, 5});
    assertThat(report.payments()).isGreaterThan(3_000);
    assertThat(report.mismatchedPayments()).as(String.join("\n", report.examples())).isZero();
  }
}
