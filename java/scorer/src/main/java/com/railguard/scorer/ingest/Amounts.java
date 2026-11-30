package com.railguard.scorer.ingest;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Parses IntrBkSttlmAmt text to integer cents with no floating point (spec 6.4). Accepts digits
 * with at most 2 decimal places, after trimming the whitespace the XSD allows; rejects zero and
 * anything that overflows long cents. Shared table: contracts/samples/amounts.jsonl.
 */
public final class Amounts {

  private static final Pattern GRAMMAR = Pattern.compile("(\\d+)(?:\\.(\\d{1,2}))?");

  private Amounts() {}

  /** Cents for a valid amount; throws IngestException(PARSE_ERROR) otherwise. */
  public static long parseCents(String text) {
    Matcher m = GRAMMAR.matcher(text.strip());
    if (!m.matches()) {
      throw new IngestException(
          ErrorCode.PARSE_ERROR,
          "amount '" + abbreviate(text) + "' is not digits with at most 2 decimal places");
    }
    String fraction = m.group(2) == null ? "00" : (m.group(2) + "0").substring(0, 2);
    long cents;
    try {
      cents = Math.addExact(Math.multiplyExact(Long.parseLong(m.group(1)), 100L), parse(fraction));
    } catch (NumberFormatException | ArithmeticException e) {
      throw new IngestException(
          ErrorCode.PARSE_ERROR, "amount '" + abbreviate(text) + "' overflows long cents");
    }
    if (cents == 0) {
      throw new IngestException(ErrorCode.PARSE_ERROR, "zero amount");
    }
    return cents;
  }

  private static long parse(String digits) {
    return Long.parseLong(digits);
  }

  private static String abbreviate(String text) {
    return text.length() <= 40 ? text : text.substring(0, 40) + "...";
  }
}
