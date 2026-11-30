package com.railguard.scorer.ingest;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/**
 * One pacs.008 credit transfer in normalized form: contract payment_event.v1 (spec 6.2). Money is
 * integer cents; createdAt is UTC with milliseconds, e.g. 2027-01-04T08:15:02.120Z.
 */
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
public record PaymentEvent(
    String uetr,
    String msgId,
    String endToEndId,
    String instrId,
    String txId,
    String createdAt,
    long amountCents,
    String currency,
    String debtorAccount,
    String debtorAgent,
    String debtorName,
    String creditorAccount,
    String creditorAgent,
    String creditorName,
    String remittanceText) {}
