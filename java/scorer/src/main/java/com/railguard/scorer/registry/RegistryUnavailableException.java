package com.railguard.scorer.registry;

/** registry-api can't answer: never to be read as "no champion" (plan D9). */
public final class RegistryUnavailableException extends Exception {

  public RegistryUnavailableException(String message) {
    super(message);
  }

  public RegistryUnavailableException(String message, Throwable cause) {
    super(message, cause);
  }
}
