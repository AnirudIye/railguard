# ISO 20022 pacs.008.001.08 schema

`pacs.008.001.08.xsd` is the official schema for FIToFICustomerCreditTransferV08, the message Railguard's simulator writes and its scorer validates.

| Item | Value |
| --- | --- |
| Source | https://www.iso20022.org/message/14231/download |
| Message set | Payments Clearing and Settlement V09 (archived, 1 February 2019), submitted by SWIFT |
| Downloaded | 30 November 2026, by Anirud in his browser (the site refuses scripted downloads) |
| Size | 58,040 bytes |
| sha256 | `cf048155f70cacd03f1f1dfadf66cba8752be93c249c267351782fd6adb023f7` |
| Generated | ISO 20022 Standards Editor build R1.6.15, 14 Feb 2019 |
| Target namespace | `urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08` |

The file is self-contained (no includes, imports or DOCTYPE) and uses CRLF line endings. `.gitattributes` marks it `-text`, so git never rewrites those line endings and the sha256 stays the same in every clone.

## Why this version

Payments Canada's Real-Time Rail usage guide for pacs.008 (RTR_Exchange_UG2025_v1.3, 3 June 2025) specifies pacs.008.001.08, which is also the spec's default (§6.4). The guide makes some optional base-schema elements mandatory. The simulator follows it: `InstgAgt`, `InstdAgt`, `SttlmInf/ClrSys/Cd = RTR`, `PmtTpInf/LclInstrm/Prtry` and `PmtId/UETR` are always present. The local instrument value `RGSIM` is fictional.

## Facts the code relies on

- **UETR:** `UUIDv4Identifier` has the pattern `[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}`, lowercase only. `PmtId/UETR` is optional (`minOccurs="0"`) in the base schema.
- **Amounts:** `ActiveCurrencyAndAmount_SimpleType` allows up to 5 fraction digits and 18 digits in total, with a minimum of 0. So 3-decimal amounts and zero pass the XSD, and Railguard rejects them itself (`PARSE_ERROR`). Negative amounts fail the XSD.
- **Currency:** `ActiveCurrencyCode` is any 3 capital letters, so `USD` passes the XSD and Railguard rejects it as `UNSUPPORTED_CURRENCY`.

## Licence

SWIFT submitted this message to ISO 20022, and [its licence](https://www.iso20022.org/sites/default/files/documents/D7/SWIFTStandards_LIC_OUT_V5_.pdf) (September 2005, linked from iso20022.org's intellectual property page) is worldwide and royalty-free. In short:

- Anyone can use the message definitions, build software with them and pass the same rights on, free of charge (section 4).
- Nobody can sell the definitions, or change them and keep the name (section 3).

The file here is unchanged, and `.gitattributes` keeps it that way, so a public repository looks covered. That's a reading of the text and not legal advice: check it before you make the repository public.
