package com.railguard.scorer.ingest;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.URL;
import java.util.Optional;
import javax.xml.XMLConstants;
import javax.xml.transform.stream.StreamSource;
import javax.xml.validation.Schema;
import javax.xml.validation.SchemaFactory;
import javax.xml.validation.Validator;
import org.xml.sax.SAXException;

/**
 * Validates messages against the pacs.008.001.08 XSD. The compiled Schema is thread-safe and
 * shared; each stream thread gets its own Validator (spec 5.1). No external DTDs or schemas.
 */
public final class XsdValidator {

  private final ThreadLocal<Validator> validators;

  public XsdValidator(URL xsd) {
    try {
      SchemaFactory factory = SchemaFactory.newInstance(XMLConstants.W3C_XML_SCHEMA_NS_URI);
      factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
      factory.setProperty(XMLConstants.ACCESS_EXTERNAL_DTD, "");
      factory.setProperty(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
      Schema schema = factory.newSchema(xsd);
      this.validators = ThreadLocal.withInitial(() -> newValidator(schema));
    } catch (SAXException e) {
      throw new IllegalStateException("cannot load XSD " + xsd, e);
    }
  }

  private static Validator newValidator(Schema schema) {
    Validator validator = schema.newValidator();
    try {
      validator.setProperty(XMLConstants.ACCESS_EXTERNAL_DTD, "");
      validator.setProperty(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
      validator.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
    } catch (SAXException e) {
      throw new IllegalStateException("cannot lock down the XSD validator", e);
    }
    return validator;
  }

  /** Empty when valid, otherwise the first validation error. */
  public Optional<String> validate(byte[] xml) {
    try {
      validators.get().validate(new StreamSource(new ByteArrayInputStream(xml)));
      return Optional.empty();
    } catch (SAXException e) {
      return Optional.of(String.valueOf(e.getMessage()));
    } catch (IOException e) {
      throw new UncheckedIOException(e);
    }
  }
}
