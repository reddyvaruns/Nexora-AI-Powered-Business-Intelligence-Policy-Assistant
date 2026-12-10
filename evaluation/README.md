# Nexora evaluation

Run the deterministic smoke evaluation from the project root:

```powershell
python -m evaluation.run_evaluations
```

`datasets/orchestration.json` checks the local intent router without calling Groq, Tavily, Qdrant, SMTP, or PostgreSQL. `datasets/policy_golden.json` records reference answers/pages extracted from the supplied handbook; `run_policy_evaluations` scores only local BM25 retrieval and is not a live semantic RAG or answer-faithfulness score. `datasets/sql_golden.json` records aggregates independently derived from the supplied CSVs; `run_sql_golden` checks those CSV references, not live PostgreSQL. The generic metrics module exposes retrieval precision/recall, citation accuracy, supported-claim ratio, SQL execution success, SQL output comparison, metric consistency, orchestration accuracy, and report completeness.

To score live RAG retrieval, add reviewed policy questions with expected source IDs/pages to a private labeled dataset and compare retrieved IDs with `retrieval_precision_recall`. To score SQL correctness, store expected outputs only for fixed, reviewed test queries and compare with `sql_result_matches`; do not run destructive statements. This repo does not fabricate gold labels for live company data.

Run the offline source-based reference checks from the project root:

```powershell
python -m evaluation.run_policy_evaluations
python -m evaluation.run_sql_golden
```
