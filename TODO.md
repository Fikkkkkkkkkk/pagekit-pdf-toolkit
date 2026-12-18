# PageKit to-do

Every planned change, fix, and new feature goes here. Move items to **Done** with the date once finished.

- Details of how each available tool works belong in [FEATURES.md](FEATURES.md).
- The long-term tool catalog and scope rules live in [DESIGN.md](DESIGN.md). A tool listed there is only scheduled once it is added here. Moving a tool into the active release still needs the user's explicit agreement.

## Up next

- [ ] Agree on the next goal: a later-milestone tool, cleanup, or deployment preparation.

## Backlog

### Cleanup
- [ ] Move `tests/test_sign_pdf.py` into `backend/tests/` so one test command covers every tool, then simplify the test commands in README.md and CLAUDE.md.
- [ ] Decide whether to share the near-identical per-tool `storage.py` cleanup code and the long 413 error chain in `backend/app/__init__.py`.
- [ ] Decide whether to keep or remove Compress PDF's older job endpoints (`jobs.py`).
- [ ] Delete the stale local branch `feature/organize-pdf`, which is fully merged and was never pushed.

### Quality
- [ ] Consider a frontend test runner or linter. Today the only frontend check is the type-check.

### Deployment (when needed)
- [ ] Choose a hosting target. HTTPS is required, and progress state needs a single worker or a shared store.

## Done

- [x] 2026-12-19: Reviewed usage hints for Merge PDF, Split PDF, and PDF to Word. They already have their own instruction sidebars, so they keep those instead of the shared `UsageHint` card. No code change.
- [x] 2026-12-19: Brought the docs up to date. Added CLAUDE.md, TODO.md, and FEATURES.md, installed the Ponytail skill, and slimmed README.md down to setup and checks.
