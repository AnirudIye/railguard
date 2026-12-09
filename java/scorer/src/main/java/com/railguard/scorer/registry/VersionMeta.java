package com.railguard.scorer.registry;

/** The inventory row of one version plus its model_meta.json, as the bytes to load. */
// The bytes are handed straight to LoadedModel and never compared, so array equality is moot.
@SuppressWarnings("ArrayRecordComponent")
public record VersionMeta(
    String modelName, int version, String status, String artifactSha256, byte[] metaJson) {}
