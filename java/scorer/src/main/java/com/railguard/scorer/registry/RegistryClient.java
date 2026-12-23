package com.railguard.scorer.registry;

import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Asks registry-api for the champion and shadow and downloads a version's metadata and ONNX bytes.
 * 404 on a deployment call is "none"; a refused connection, a timeout, a 5xx, an unexpected status,
 * a body that isn't the JSON promised or an answer about another model or version is {@link
 * RegistryUnavailableException}, never "none".
 */
// Not final: ModelSyncTest fakes registry-api by overriding the four calls.
public class RegistryClient {

  private static final JsonMapper JSON = JsonMapper.builder().build();

  private final HttpClient http;
  private final String base;
  private final String name;
  private final String model; // the model's path, its name encoded
  private final Duration timeout;

  public RegistryClient(URI base, String modelName, Duration timeout) {
    this.http = HttpClient.newBuilder().connectTimeout(timeout).build();
    this.base = base.toString().replaceAll("/+$", "");
    this.name = modelName;
    this.model =
        "/models/" + URLEncoder.encode(modelName, StandardCharsets.UTF_8).replace("+", "%20");
    this.timeout = timeout;
  }

  public Optional<Deployment> champion() throws RegistryUnavailableException {
    return deployment("champion");
  }

  public Optional<Deployment> shadow() throws RegistryUnavailableException {
    return deployment("shadow");
  }

  public VersionMeta meta(int version) throws RegistryUnavailableException {
    String path = model + "/versions/" + version + "/meta";
    byte[] body = get(path).orElseThrow(() -> new RegistryUnavailableException("404 for " + path));
    try {
      JsonNode node = JSON.readTree(body);
      VersionMeta m =
          new VersionMeta(
              text(node, "model_name"),
              number(node, "version"),
              text(node, "status"),
              text(node, "artifact_sha256"),
              JSON.writeValueAsBytes(object(node, "meta")));
      if (!m.modelName().equals(name) || m.version() != version) {
        throw new RegistryUnavailableException(
            "answer about " + m.modelName() + " v" + m.version() + " from " + path);
      }
      return m;
    } catch (JacksonException e) {
      throw new RegistryUnavailableException("unreadable body from " + path, e);
    }
  }

  public byte[] artifact(int version) throws RegistryUnavailableException {
    String path = model + "/versions/" + version + "/artifact";
    return get(path).orElseThrow(() -> new RegistryUnavailableException("404 for " + path));
  }

  private Optional<Deployment> deployment(String slot) throws RegistryUnavailableException {
    String path = model + "/" + slot;
    Optional<byte[]> body = get(path);
    if (body.isEmpty()) {
      return Optional.empty();
    }
    try {
      JsonNode node = JSON.readTree(body.get());
      Deployment d =
          new Deployment(
              text(node, "model_name"),
              number(node, "version"),
              text(node, "status"),
              text(node, "artifact_sha256"));
      if (!d.modelName().equals(name)) {
        throw new RegistryUnavailableException("answer about " + d.modelName() + " from " + path);
      }
      return Optional.of(d);
    } catch (JacksonException e) {
      throw new RegistryUnavailableException("unreadable body from " + path, e);
    }
  }

  /** The body of a 200; empty on 404; anything else can't be answered. */
  private Optional<byte[]> get(String path) throws RegistryUnavailableException {
    HttpRequest request = HttpRequest.newBuilder(URI.create(base + path)).timeout(timeout).build();
    CompletableFuture<HttpResponse<byte[]>> pending =
        http.sendAsync(request, HttpResponse.BodyHandlers.ofByteArray());
    try {
      // The request timeout covers only the headers; this bounds the body read too.
      HttpResponse<byte[]> response = pending.get(timeout.toMillis(), TimeUnit.MILLISECONDS);
      return switch (response.statusCode()) {
        case 200 -> Optional.of(response.body());
        case 404 -> Optional.empty();
        default ->
            throw new RegistryUnavailableException(
                "registry-api answered " + response.statusCode() + " for " + path);
      };
    } catch (ExecutionException e) {
      throw new RegistryUnavailableException("registry-api unreachable for " + path, e);
    } catch (TimeoutException e) {
      pending.cancel(true);
      throw new RegistryUnavailableException("registry-api timed out for " + path, e);
    } catch (InterruptedException e) {
      pending.cancel(true);
      Thread.currentThread().interrupt();
      throw new RegistryUnavailableException("interrupted fetching " + path, e);
    }
  }

  private static String text(JsonNode node, String field) throws JacksonException {
    JsonNode v = node.get(field);
    if (v == null || !v.isString()) {
      throw new tools.jackson.core.exc.StreamReadException(null, "no string " + field);
    }
    return v.asString();
  }

  private static int number(JsonNode node, String field) throws JacksonException {
    JsonNode v = node.get(field);
    if (v == null || !v.isInt()) {
      throw new tools.jackson.core.exc.StreamReadException(null, "no integer " + field);
    }
    return v.intValue();
  }

  private static JsonNode object(JsonNode node, String field) throws JacksonException {
    JsonNode v = node.get(field);
    if (v == null || !v.isObject()) {
      throw new tools.jackson.core.exc.StreamReadException(null, "no object " + field);
    }
    return v;
  }
}
