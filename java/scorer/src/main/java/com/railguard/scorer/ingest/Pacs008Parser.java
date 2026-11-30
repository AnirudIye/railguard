package com.railguard.scorer.ingest;

import java.io.StringReader;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import javax.xml.stream.XMLStreamException;
import javax.xml.stream.XMLStreamReader;

/**
 * Pulls the payment_event fields out of a pacs.008 message with StAX (spec 6.4). DTDs, entity
 * references and external entities are refused, so entity-expansion attacks can't run.
 */
final class Pacs008Parser {

  static final String NAMESPACE = "urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08";
  static final String GRP = "Document/FIToFICstmrCdtTrf/GrpHdr/";
  static final String TX = "Document/FIToFICstmrCdtTrf/CdtTrfTxInf/";
  private static final String TX_ELEMENT = "Document/FIToFICstmrCdtTrf/CdtTrfTxInf";
  static final String AMOUNT = TX + "IntrBkSttlmAmt";
  private static final Set<String> FIELDS =
      Set.of(
          GRP + "MsgId",
          GRP + "CreDtTm",
          GRP + "NbOfTxs",
          TX + "PmtId/InstrId",
          TX + "PmtId/EndToEndId",
          TX + "PmtId/TxId",
          TX + "PmtId/UETR",
          AMOUNT,
          TX + "Dbtr/Nm",
          TX + "DbtrAcct/Id/Othr/Id",
          TX + "DbtrAgt/FinInstnId/ClrSysMmbId/MmbId",
          TX + "CdtrAgt/FinInstnId/ClrSysMmbId/MmbId",
          TX + "Cdtr/Nm",
          TX + "CdtrAcct/Id/Othr/Id",
          TX + "RmtInf/Ustrd");

  /** Field text by path (first occurrence), the amount's Ccy, and the transaction count. */
  record Parsed(Map<String, String> fields, String currency, int transactions) {
    String get(String path) {
      return fields.get(path);
    }
  }

  private final XMLInputFactory factory;

  Pacs008Parser() {
    factory = XMLInputFactory.newFactory();
    factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
    factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
    factory.setProperty(XMLInputFactory.IS_NAMESPACE_AWARE, true);
  }

  Parsed parse(String xml) {
    Map<String, String> fields = new HashMap<>();
    Deque<String> path = new ArrayDeque<>();
    String currency = null;
    int transactions = 0;
    XMLStreamReader reader = null;
    try {
      reader = factory.createXMLStreamReader(new StringReader(xml));
      while (reader.hasNext()) {
        switch (reader.next()) {
          case XMLStreamConstants.DTD ->
              throw new IngestException(ErrorCode.PARSE_ERROR, "DOCTYPE is not allowed");
          case XMLStreamConstants.ENTITY_REFERENCE ->
              throw new IngestException(ErrorCode.PARSE_ERROR, "entity references are not allowed");
          case XMLStreamConstants.START_ELEMENT -> {
            if (path.isEmpty() && !NAMESPACE.equals(reader.getNamespaceURI())) {
              throw new IngestException(
                  ErrorCode.XSD_INVALID,
                  "root namespace is '" + reader.getNamespaceURI() + "', expected " + NAMESPACE);
            }
            path.addLast(reader.getLocalName());
            String at = String.join("/", path);
            if (at.equals(TX_ELEMENT)) {
              transactions++;
            }
            if (FIELDS.contains(at)) {
              if (at.equals(AMOUNT)) {
                currency = reader.getAttributeValue(null, "Ccy");
              }
              fields.putIfAbsent(at, reader.getElementText()); // consumes the end tag
              path.removeLast();
            }
          }
          case XMLStreamConstants.END_ELEMENT -> path.removeLast();
          default -> {}
        }
      }
    } catch (XMLStreamException e) {
      throw new IngestException(ErrorCode.PARSE_ERROR, "not well-formed XML: " + e.getMessage());
    } finally {
      close(reader);
    }
    return new Parsed(fields, currency, transactions);
  }

  private static void close(XMLStreamReader reader) {
    if (reader == null) {
      return;
    }
    try {
      reader.close();
    } catch (XMLStreamException e) {
      // Nothing to release beyond the in-memory reader.
    }
  }
}
