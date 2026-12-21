# ADR-016: A Tier 2 credit default model on Freddie Mac loan data

Status: accepted, 21 Dec 2026

## Context

Spec §14 M10 asks for a second, lower-tier model to go through the workbench: a mortgage default model on Freddie Mac's Single-Family Loan-Level Dataset, batch only. The plan is `docs/superpowers/plans/2026-12-21-railguard-m10.md`. This is the first real data in the project. ADR-006 (synthetic data only) still holds for the fraud side.

## Decision

On 21 Dec 2026 the plan's six recommendations were put to Anirud, who answered by telling the work to continue until M10 is finished, without changing any of them. They're recorded as that, not as six separate answers.

- D1. Years: train on loans made in 1999 to 2018, calibrate on 2021 and 2022, test on 2023 and 2024. 2019 and 2020 are left out because COVID forbearance is reported as delinquency. 2025 and 2026 are left out because part of each year has no full 12 months of reports. This was fixed before anyone computed a default rate.
- D2. PAR-002 and EXPL-002 return NA for this model with the reason "batch only: no Java scorer". This departs from §10.5, which requires both at Tier 2.
- D3. The rule baseline refers a loan if its credit score is below 660, its LTV is above 95 or its DTI is above 45.
- D4. The model refers at most the 5% of calibration-year loans with the highest scores to manual review. It never declines a loan (`t_block` is null).
- D5. State, metropolitan area, postal code and seller are not features. They can stand in for protected characteristics, and the data has none to test against.
- D6. Credit result numbers go in `PROGRESS.md` and the local report, not the README.

- D7. `credit1` (`contracts/features/features.credit1.yaml`) has 18 features. A value that Freddie Mac marks "not available" becomes -1. `rate_spread`, `log_upb` and `term_months` have no missing marker: they're never blank in the source, and a spread can really be -1.
- D8. `rate_spread` compares a loan's rate with the median of the sampled loans from its origination quarter and term band. That median covers the whole quarter, so it isn't known on the day a loan is made.
- D9. DATA-001's missing-rate ranges come from the training years only: the lowest and highest yearly rate, widened by 0.05, rounded outward to two decimals and clipped to 0 and 1.
- D10. The dataset reuses `rg_train.dataset.Dataset`, so its columns keep the payments names: `uetr` holds the loan ID padded to 36 characters, `is_fraud` the default flag and `amount_cents` the original balance. Renaming them would touch every suite test and the dataset hash. Nothing shown to a reader uses those words.
- D11. The loan ID decides the origination year. A sample file can hold a few loans from the next year, which count in the year their ID says.
- D12. The scorecard's bins are smoothed with half a default plus the matching share of good loans, 0.5 x goods / defaults. The plan added 0.5 to both counts, which at one default per 260 loans would score an almost empty bin as very risky. An empty bin is now neutral. This was set before any model was trained on the real data.
- D13. After an independent review, `model_meta.json` lists the scorecard's bins without loan or default counts, and with weights of evidence rounded to two decimals. An exact weight and the split's totals would give a small count back. The credit evaluation page has no charts, and the report's reliability chart leaves out groups with 1 to 9 defaults.
- D14. The workbench works out the as-of day, the maturity, the splits, the quarter count, the role and the kind of model itself. It opens a HIGH finding if `model_meta.json` says something else, and the report shows its own values.

The outcome covers the calendar months from the first payment to 11 months later:

1. Default: 90 or more days delinquent in any report, or REO, or a zero balance code of 02, 03 or 09.
2. Unknown, and left out: sold, securitised or removed for a defect (codes 15, 16, 96) before the window ends; no report in the window, which mostly means that the reports start after it; reports that stop with no reason; every status "not reported"; or a window that ends after June 2026.
3. No default: everything else, including a loan paid off early or before its first payment was due. Some of these loans have fewer than 12 reports, because their reports start partway through the window. A default that was cured before the reports started wouldn't show.

An independent review on 21 Dec 2026 found that the first build got two cases wrong: it counted a loan paid off before its first payment as unknown, and it counted a loan whose window ends after June 2026 if that loan had already defaulted or ended. Both are fixed, and the versions trained on the first build are superseded.

## The data and its terms

Source: Freddie Mac Single-Family Loan-Level Dataset, sample files, Release 48, with activity to 30 June 2026. Anirud signed in, said on 21 Dec 2026 that the terms are fine for this use, and asked for the files to be downloaded. That replaces the spec's "Don't download it on his behalf".

- The data is for personal and research use. It is never redistributed, and nobody tries to identify a borrower.
- Published results are non-commercial and must not let anyone rebuild any part of the data.
- No loan row, loan ID or trained credit model goes into git, a log, a report or a doc. Tests use generated loans.
- `make demo-m10` can't run from a clean clone alone (§2.1), because the files need a Freddie Mac sign-in. They go in `data/freddie/raw/`.

The files are pipe-delimited with no header. Origination files have 31 columns, in the data guide's order. Performance files have 35: the guide's 34 in order, then one the guide text doesn't list, which is mostly blank and otherwise a dollar amount. The loader reads performance columns 1 to 10 only.

| File | Bytes | Loans | Monthly reports | sha256 |
| --- | --- | --- | --- | --- |
| sample_1999.zip | 36,017,674 | 50,000 | 2,503,826 | `b6856604c4e033e01740221ee5cd80f6621ce6132f9d5ae507a1f6792c3e3660` |
| sample_2000.zip | 20,320,360 | 50,000 | 1,443,310 | `511c105da3caf34a19093a207b1e4ffc3b7b0f045db3d4c52a6e584c5e78f736` |
| sample_2001.zip | 28,577,890 | 50,000 | 1,977,801 | `f4d9f32e37c43ac10dbd57bc0cadc5aa55e390a3359fadc244a19890480a7d38` |
| sample_2002.zip | 36,332,099 | 50,000 | 2,497,266 | `2242e100a42e02387d0114779b1f66b046abd7cfaabedc0897520d5266274318` |
| sample_2003.zip | 59,261,313 | 50,000 | 4,080,343 | `2b113dd630978eb907f38743de3d89eb3047a0d916be37179d7d3f7b3923c3af` |
| sample_2004.zip | 57,846,491 | 50,000 | 3,988,198 | `b3494418210179db76896464fcddc617bbb6921279bcbd72feb2b3cc233e3f76` |
| sample_2005.zip | 57,057,291 | 50,000 | 3,880,689 | `27a82584e56ae9c061a9ff58940be6783da585158a4234e2480bb4a9126a1803` |
| sample_2006.zip | 47,914,434 | 50,000 | 3,206,738 | `5a704b2ba4b8bfe4571331dccf6ed6cdd4b1e4181ede434932e2769518abee1a` |
| sample_2007.zip | 45,825,700 | 50,000 | 3,015,985 | `7704cd03e7ddc2a373fd34fea0f0286d80863db19c7d4d9e6d32e5e0e03736b3` |
| sample_2008.zip | 36,923,529 | 50,000 | 2,459,814 | `e279a97b0f899b5736a1a657b8137afb0aa1c22fc3208a606459f6db7e77d4f7` |
| sample_2009.zip | 47,340,824 | 50,000 | 3,166,993 | `3c4c986651f890dfc3c88bdf0380ce4abfd8e16c99bc96ef57e0ed4c38595702` |
| sample_2010.zip | 52,152,912 | 50,000 | 3,455,416 | `c57625e99ef5ef615139ea3b912cda7b4c9a8f3313b88dae0fe95feae6bbc0ac` |
| sample_2011.zip | 55,817,888 | 50,000 | 3,645,574 | `a35a45170f16023e13ab24ef998f256a63e47b977ec4a54e636e84672165585b` |
| sample_2012.zip | 71,004,689 | 50,000 | 4,538,907 | `05392148095fb323be1d06fb94eb0939a52c0f5620f9799e8f378fdf2bd0c992` |
| sample_2013.zip | 66,495,375 | 50,000 | 4,228,916 | `e35f93f12bcc1408497de0c3ba7650d9dc4b05c0ac1c2077c7731cb5d7dd192a` |
| sample_2014.zip | 53,736,839 | 50,000 | 3,420,282 | `09d4f890ba9ec4e2c01acc9f39abee439b7151ec77462b7c5f91de9903f1e57c` |
| sample_2015.zip | 56,023,644 | 50,000 | 3,501,425 | `b07254b7ad222a41572ca8ad5ced4c17412391bc3b1bfdaf73c70e67ce79d4c9` |
| sample_2016.zip | 55,627,770 | 50,000 | 3,421,458 | `6af6b0fd41756e6c101ff39c0ae33db087a3a2fc6b3b72df4c934db6d534aec1` |
| sample_2017.zip | 46,631,238 | 50,000 | 2,837,053 | `de74a5bdda8d8a72b64709c75aec22c08fdc2b8e16d71b52f90e2e9818431834` |
| sample_2018.zip | 34,427,349 | 50,000 | 2,089,132 | `436616d0e628b85572fbaba144b2ce2c26e92cee6940116f9ebaf1e611aeb284` |
| sample_2019.zip | 33,101,938 | 50,000 | 1,977,122 | `e943fe71352c414a3efd8b039a78689af0ffd422ab7a8e23423f5957918b9707` |
| sample_2020.zip | 43,560,997 | 50,000 | 2,611,030 | `2487090c7bfa88e3831183e2eb633109004d3a427e031cca64ea790c04a40ded` |
| sample_2021.zip | 43,915,123 | 50,000 | 2,657,066 | `cc31fd0fcc8206797c549353ddb4b57486cdf0fd4ef87fb2b2c9a48082faf787` |
| sample_2022.zip | 34,704,355 | 50,000 | 2,151,863 | `53055dcb1f49bde3263ec371d5051b4ad1ca7fb8c102a4a12279178da4c10bb1` |
| sample_2023.zip | 24,651,747 | 50,000 | 1,567,055 | `b3645dfa849d1928828019721f643e21b54cb4429f0a5ea246c19cfcc6b5bb80` |
| sample_2024.zip | 16,843,435 | 50,000 | 1,074,005 | `757aa308feb66d4dd00061241cde08734f4a17d7daf3a96858e1ab8098d1bae4` |
| sample_2025.zip | 8,436,255 | 50,000 | 541,883 | `1881f7b452212cae43849dddd3b31a192ad2522cde8a987dd9930b1e146876e0` |
| sample_2026.zip | 1,386,012 | 25,000 | 63,330 | `09a72bbce1706a2246033fd48fd58ee0ac291fc7b954bb10a8a5ad832affa364` |

## Alternatives considered

- A random split instead of whole years: it would hide the change in default rates between years, which is what a lender faces.
- Renaming the dataset's payments columns: more honest names, but it would touch every suite test and change the payments dataset hash (D10).
- Changing a threshold so that a credit model passes: the thresholds were set for the workbench, not for this result, so a failure stays a failure.

## Consequences

- The workbench now handles two domains. `meta["domain"]` picks the dataset, the baselines and the report's words, and a missing value means payments.
- A credit version can be approved but never deployed: `rg-wb promote` refuses it, and the scorer asks only for `fraud_gbm`.
- The project holds real data for the first time, under terms that limit what can be published. The threat model has an entry for it.
- The test years give eight quarters, so the confidence intervals are probably too narrow. The report says so.
