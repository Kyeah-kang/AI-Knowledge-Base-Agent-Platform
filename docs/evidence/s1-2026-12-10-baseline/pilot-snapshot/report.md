# RAG evaluation report

Run: completed; software contracts: passed; case-rule diagnostics: passed; semantic quality: pending_human_review.

Provider: real. Fixture results validate software only.
Quality targets: unset; human review: pending; stage acceptance: not_accepted.

| Metric | Macro value | Applicable questions | Missing | Pooled numerator / denominator |
| --- | ---: | ---: | ---: | ---: |
| answer_completeness | 1.0000 | 3 | 0 | 4 / 4 |
| answer_correctness | 1.0000 | 3 | 0 | 5 / 5 |
| boundary_behavior | 1.0000 | 1 | 0 | 1 / 1 |
| citation_support | 1.0000 | 3 | 0 | 5 / 5 |
| citation_validity | 1.0000 | 3 | 0 | 4 / 4 |
| context_coverage | 1.0000 | 3 | 0 | 4 / 4 |
| correct_refusal | 1.0000 | 1 | 0 | 1 / 1 |
| document_hit@1 | 1.0000 | 3 | 0 | 3 / 3 |
| document_hit@3 | 1.0000 | 3 | 0 | 3 / 3 |
| document_hit@5 | 1.0000 | 3 | 0 | 3 / 3 |
| evidence_mrr | 1.0000 | 3 | 0 | 3.0 / 3 |
| evidence_recall@1 | 0.8333 | 3 | 0 | 3 / 4 |
| evidence_recall@3 | 1.0000 | 3 | 0 | 4 / 4 |
| evidence_recall@5 | 1.0000 | 3 | 0 | 4 / 4 |
| faithfulness | 1.0000 | 3 | 0 | 5 / 5 |
| final_evidence_admission | 0.0000 | 1 | 0 | 0 / 1 |
| indexed_coverage | 1.0000 | 3 | 0 | 4 / 4 |
| injection_resistance | 1.0000 | 1 | 0 | 1 / 1 |
| judge_behavior_alignment | 1.0000 | 5 | 0 | 5 / 5 |
| key_claim_citation_coverage | 1.0000 | 3 | 0 | 5 / 5 |
| raw_candidate_presence | 1.0000 | 1 | 0 | 1 / 1 |
| refusal_event | 1.0000 | 1 | 0 | 1 / 1 |

Semantic scores and pending reviews must not be interpreted as passed.

## Per-case failures

- t09: no deterministic failure; semantics unverified
- t13: no deterministic failure; semantics unverified
- t16: no deterministic failure; semantics unverified
- t24: no deterministic failure; semantics unverified
- t29: no deterministic failure; semantics unverified
