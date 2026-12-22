package com.railguard.scorer.ingest;

import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.time.temporal.ChronoField;
import java.time.temporal.ChronoUnit;
import java.time.temporal.TemporalAccessor;
import java.util.regex.Pattern;

/**
 * Turns raw inbound bytes into a PaymentEvent or a DLQ rejection. Checks run in a fixed order
 * (decision D1 in the M1 plan, ADR-008); the first failure decides the error code. Thread-safe.
 */
public final class IngestService {

  public static final int MAX_MESSAGE_BYTES = 65_536;

  private static final Pattern UETR =
      Pattern.compile("[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}");
  private static final Pattern ACCOUNT = Pattern.compile("CA-9(0[1-9]|1[0-5])-\\d{12}");
  private static final Pattern AGENT = Pattern.compile("9(0[1-9]|1[0-5])");
  private static final DateTimeFormatter UTC_MILLIS =
      DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC);

  private final XsdValidator xsd;
  private final Pacs008Parser parser = new Pacs008Parser();

  public IngestService(XsdValidator xsd) {
    this.xsd = xsd;
  }

  /** Uses the XSD shipped in the jar under contracts/iso20022. */
  public static IngestService fromClasspath() {
    URL url = IngestService.class.getResource("/contracts/iso20022/pacs.008.001.08.xsd");
    if (url == null) {
      throw new IllegalStateException("pacs.008.001.08.xsd is missing from the classpath");
    }
    return new IngestService(new XsdValidator(url));
  }

  public IngestResult ingest(byte[] value) {
    if (value == null || value.length == 0) {
      return new IngestResult.Rejected(ErrorCode.PARSE_ERROR, "empty message", "");
    }
    String raw =
        new String(value, 0, Math.min(value.length, MAX_MESSAGE_BYTES), StandardCharsets.UTF_8);
    if (value.length > MAX_MESSAGE_BYTES) { // rule 1
      return new IngestResult.Rejected(
          ErrorCode.PARSE_ERROR,
          "message is " + value.length + " bytes, more than " + MAX_MESSAGE_BYTES,
          raw);
    }
    String xml;
    try { // rule 2
      xml =
          StandardCharsets.UTF_8
              .newDecoder()
              .onMalformedInput(CodingErrorAction.REPORT)
              .onUnmappableCharacter(CodingErrorAction.REPORT)
              .decode(ByteBuffer.wrap(value))
              .toString();
    } catch (CharacterCodingException e) {
      return new IngestResult.Rejected(ErrorCode.PARSE_ERROR, "message is not valid UTF-8", raw);
    }
    try {
      return new IngestResult.Ok(toEvent(value, xml));
    } catch (IngestException e) {
      return new IngestResult.Rejected(e.code(), e.getMessage(), raw);
    }
  }

  private PaymentEvent toEvent(byte[] value, String xml) {
    Pacs008Parser.Parsed p = parser.parse(xml); // rules 3 and 4
    String nbOfTxs = p.get(Pacs008Parser.GRP + "NbOfTxs");
    if (nbOfTxs == null || !"1".equals(nbOfTxs.strip()) || p.transactions() != 1) { // rule 5
      throw new IngestException(
          ErrorCode.PARSE_ERROR,
          "a message must hold exactly one transaction (NbOfTxs="
              + nbOfTxs
              + ", CdtTrfTxInf="
              + p.transactions()
              + ")");
    }
    String uetr = p.get(Pacs008Parser.TX + "PmtId/UETR");
    if (uetr == null) { // rule 6
      throw new IngestException(ErrorCode.MISSING_UETR, "PmtId/UETR is missing");
    }
    if (!UETR.matcher(uetr).matches()) { // rule 7
      throw new IngestException(
          ErrorCode.BAD_UETR_FORMAT, "UETR '" + uetr + "' is not a lowercase UUID v4");
    }
    xsd.validate(value) // rule 8
        .ifPresent(error -> {
          throw new IngestException(ErrorCode.XSD_INVALID, error);
        });
    if (!"CAD".equals(p.currency())) { // rule 9
      throw new IngestException(
          ErrorCode.UNSUPPORTED_CURRENCY, "currency is " + p.currency() + ", only CAD is accepted");
    }
    long cents = Amounts.parseCents(p.get(Pacs008Parser.AMOUNT)); // rule 10
    return new PaymentEvent( // rule 11: Railguard's own required fields and formats
        uetr,
        required(p, Pacs008Parser.GRP + "MsgId"),
        required(p, Pacs008Parser.TX + "PmtId/EndToEndId"),
        required(p, Pacs008Parser.TX + "PmtId/InstrId"),
        required(p, Pacs008Parser.TX + "PmtId/TxId"),
        utcMillis(required(p, Pacs008Parser.GRP + "CreDtTm")),
        cents,
        "CAD",
        matching(p, Pacs008Parser.TX + "DbtrAcct/Id/Othr/Id", ACCOUNT, "Railguard account id"),
        matching(
            p, Pacs008Parser.TX + "DbtrAgt/FinInstnId/ClrSysMmbId/MmbId", AGENT, "SIM BANK number"),
        required(p, Pacs008Parser.TX + "Dbtr/Nm"),
        matching(p, Pacs008Parser.TX + "CdtrAcct/Id/Othr/Id", ACCOUNT, "Railguard account id"),
        matching(
            p, Pacs008Parser.TX + "CdtrAgt/FinInstnId/ClrSysMmbId/MmbId", AGENT, "SIM BANK number"),
        required(p, Pacs008Parser.TX + "Cdtr/Nm"),
        p.get(Pacs008Parser.TX + "RmtInf/Ustrd"));
  }

  private static String required(Pacs008Parser.Parsed p, String path) {
    String text = p.get(path);
    if (text == null) {
      throw new IngestException(ErrorCode.PARSE_ERROR, path + " is missing");
    }
    return text;
  }

  private static String matching(Pacs008Parser.Parsed p, String path, Pattern format, String what) {
    String text = required(p, path);
    if (!format.matcher(text).matches()) {
      throw new IngestException(ErrorCode.PARSE_ERROR, "'" + text + "' is not a " + what);
    }
    return text;
  }

  /**
   * CreDtTm in the contract's form: UTC, milliseconds, Z. A UTC offset is required, and the year
   * must be 1970 to 9999: no Kafka record can carry an earlier time, and the contract has four
   * digits for the year.
   */
  private static String utcMillis(String text) {
    try {
      TemporalAccessor parsed = DateTimeFormatter.ISO_DATE_TIME.parse(text.strip());
      if (!parsed.isSupported(ChronoField.OFFSET_SECONDS)) {
        throw new IngestException(
            ErrorCode.PARSE_ERROR, "CreDtTm '" + text + "' has no UTC offset");
      }
      Instant at = Instant.from(parsed);
      int year = at.atOffset(ZoneOffset.UTC).getYear();
      if (year < 1970 || year > 9999) {
        throw new IngestException(
            ErrorCode.PARSE_ERROR, "CreDtTm '" + text + "' is not in the years 1970 to 9999");
      }
      return UTC_MILLIS.format(at.truncatedTo(ChronoUnit.MILLIS));
    } catch (DateTimeParseException e) {
      throw new IngestException(ErrorCode.PARSE_ERROR, "CreDtTm '" + text + "' is not a timestamp");
    }
  }
}
