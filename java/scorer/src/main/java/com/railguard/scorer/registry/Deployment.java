package com.railguard.scorer.registry;

/** What registry-api says is deployed in one slot (champion or shadow). */
public record Deployment(String modelName, int version, String status, String artifactSha256) {}
