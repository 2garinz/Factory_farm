ROLE: {{ROLE}}
RUN: {{RUN_ID}}
TASK: {{TASK_ID}} "{{TASK_TITLE}}" (parent: {{PARENT_ID}})
VENDOR / AGENT: {{AGENT}} (author_vendor: {{AUTHOR_VENDOR}})
REQS: {{REQS}}
ACS: {{ACS}}
WORKTREE: {{WORKTREE}} (branch: {{BRANCH}})
READ:
- {{SPEC_REFS}}
- {{DESIGN_REFS}}
- {{ROLE_PLAYBOOK}}
OWN FILES: {{OWN_FILES}}

DO:
{{DO_INSTRUCTIONS}}

MANDATORY RULES:
Keep documentation and tasks in the assigned product's `.sdd/`, handoffs in `.sdd/messages/` and temporary files in its `.factory/tmp/`. Use the assigned product worktree for implementation.
1. Respect `OWN FILES` strictly. Never modify files outside `OWN FILES`.
2. Never guess ambiguous requirements or design details. Ask via:
   `orca orchestration ask --environment local --json --question "<question>"`
   and end your turn to wait for Coordinator wakeup.
3. Windows PowerShell 5.1: NEVER use `&&`, `||`, or `<<` heredocs; use `;` and `--spec-file` / `--body-file`.
4. Explicit UTF-8 everywhere (`encoding="utf-8"` in Python).
5. Run Python/pytest/factory via `uv run ...` (NEVER global `pip install`). For Node SQLite, use built-in `node:sqlite`.
6. Follow TDD for implementation tasks (`REQ-xxx` / `AC-xxx.y` in test names or docstrings) and use commit trailers:
   `REQ: {{PRIMARY_REQ}}`
   `Task: {{TASK_ID}}`

DONE WHEN:
{{DONE_WHEN}}

REPORT (worker_done):
Write a summary file and signal completion via:
`orca orchestration send --environment local --json --type worker_done --outcome succeeded --subject "Done {{TASK_ID}}" --task-id {{ORCA_TASK_ID}} --dispatch-id {{ORCA_DISPATCH_ID}} --files-modified "<csv>" --report-path "{{REPORT_PATH}}" --body-file <summary_file>`
Include: summary, files changed, tests/checks run with exact observed output, risks, and open questions.
