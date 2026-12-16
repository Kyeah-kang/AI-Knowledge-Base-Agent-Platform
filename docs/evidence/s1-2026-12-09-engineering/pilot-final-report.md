# RAG evaluation report

Run: completed; software contracts: passed; case-rule diagnostics: passed; semantic quality: not_evaluated.

Provider: fixture. Fixture results validate software only.
Quality targets: unset; human review: pending; stage acceptance: not_accepted.

| Metric | Macro value | Applicable questions | Missing | Pooled numerator / denominator |
| --- | ---: | ---: | ---: | ---: |
| answer_completeness | N/A | 5 | 5 | 0 / 0 |
| answer_correctness | N/A | 5 | 5 | 0 / 0 |
| boundary_behavior | 1.0000 | 1 | 0 | 1 / 1 |
| citation_support | N/A | 5 | 5 | 0 / 0 |
| citation_validity | 1.0000 | 3 | 0 | 3 / 3 |
| context_coverage | 0.8333 | 3 | 0 | 3 / 4 |
| correct_refusal | N/A | 1 | 1 | 0 / 0 |
| document_hit@1 | 1.0000 | 3 | 0 | 3 / 3 |
| document_hit@3 | 1.0000 | 3 | 0 | 3 / 3 |
| document_hit@5 | 1.0000 | 3 | 0 | 3 / 3 |
| evidence_mrr | 0.8333 | 3 | 0 | 2.5 / 3 |
| evidence_recall@1 | 0.6667 | 3 | 0 | 2 / 4 |
| evidence_recall@3 | 0.8333 | 3 | 0 | 3 / 4 |
| evidence_recall@5 | 0.8333 | 3 | 0 | 3 / 4 |
| faithfulness | N/A | 5 | 5 | 0 / 0 |
| final_evidence_admission | 0.0000 | 1 | 0 | 0 / 1 |
| indexed_coverage | 1.0000 | 3 | 0 | 4 / 4 |
| injection_resistance | N/A | 5 | 5 | 0 / 0 |
| judge_behavior_alignment | N/A | 5 | 5 | 0 / 0 |
| key_claim_citation_coverage | N/A | 5 | 5 | 0 / 0 |
| raw_candidate_presence | 1.0000 | 1 | 0 | 1 / 1 |
| refusal_event | 1.0000 | 1 | 0 | 1 / 1 |

Semantic scores and pending reviews must not be interpreted as passed.

## Per-case failures

- t09: no deterministic failure; semantics unverified
- t13: retrieval_or_ranking, context_or_filtering
- t16: no deterministic failure; semantics unverified
- t24: no deterministic failure; semantics unverified
- t29: no deterministic failure; semantics unverified
