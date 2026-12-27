# Eval Results

Persisted judge-agent assessments, organized by tested model:

```text
results/
└── <model>/
    └── <eval-name>.md
```

Candidate source code and temporary workspaces under `/tmp/eval-runs/` are never committed to git (cleanup of `/tmp/eval-runs/` is currently disabled while the eval suite is being finalized); only the assessment reports live here.
