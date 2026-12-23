# CLAUDE.md

PageKit is a student-focused PDF toolkit: a React + TypeScript + Vite frontend (`frontend/`) and a Flask backend (`backend/`). All processing is local, except that HTML to PDF opens the web address a visitor gives. There are no accounts, no database, and no environment variables.

**Read [DESIGN.md](DESIGN.md) before changing behavior.** It holds the agreed release scope, technology decisions, file-privacy rules, and the definition of done. [FEATURES.md](FEATURES.md) describes how each available tool works. [TODO.md](TODO.md) is the to-do list: check it at the start of a task, add new requests and found issues to it, and move finished items to **Done** with the date. [README.md](README.md) introduces the project to visitors on GitHub: highlights, screenshots (`docs/screenshots/`), setup, and checks. Keep tool details in FEATURES.md, and update its tool table and count when a tool is added.

## Commands (Windows / PowerShell)

```powershell
# Frontend (from frontend/). Use npm.cmd if PowerShell blocks npm.ps1.
npm install
npm run dev                         # Vite on :5173, proxies /api to 127.0.0.1:5000
npm run build                       # tsc -b + vite build: the type-check
npx tsc -p tsconfig.app.json --noEmit   # type-check without writing dist/

# Backend (from backend/)
.\.venv\Scripts\python -m flask --app app run --debug
.\.venv\Scripts\python -m unittest discover -s tests      # all backend tests
```

Run the backend tests plus the type-check before calling work done. There is no frontend test runner or linter.

## Hard rules

- **Do not change scope or technology silently.** Adding a tool to the active release, adding a dependency, or bringing in an external service needs the user's explicit agreement. Explain the blocker and propose the smallest change first.
- **Never make a planned tool look usable.** Only set `available: true` in `frontend/src/features/tool-catalog/catalog.ts` once the tool works end to end.
- **File privacy:** each request uses a private temp folder with an unpredictable name, deleted after processing or an error. Abandoned folders are removed after 15 minutes. Outputs are returned from memory and never stored on the server. Never log document contents, passwords, or filenames. Never trust client-supplied paths or filenames.
- **Progress must be real:** report completed work units, never time-based estimates. Never show 100% before the output response is ready. Support cancellation via `ProgressCancelled`.
- **Original identity:** do not copy iLovePDF (or any other product's) branding, layouts, assets, or copy.
- **Be honest about limits** in the UI and FEATURES.md. For example, Crop is not redaction, Sign is visual only, and PDF to Word can misread scans.

## Coding approach

- On coding tasks, apply @.claude/skills/ponytail/SKILL.md by default (full level): make the smallest complete change and reuse what the codebase already has.
- Preserve existing working code. Do not rewrite, restructure, or "clean up" working code outside the task unless asked.

## Architecture conventions

- **One folder per tool, on both sides:** `frontend/src/features/<kebab-name>/` and `backend/app/features/<snake_name>/`.
  - Backend package: `routes.py` (blueprint), `validation.py`, `processing.py`, `storage.py` (temp folder plus `cleanup_stale_requests`).
  - Frontend folder: `<Tool>Page.tsx`, `api.ts`, `types.ts`, `<tool>.css`, and optionally `preview.ts` or `thumbnails.ts` (PDF.js).
- **Share code only when several tools actually need it.** Existing shared code: `backend/app/shared/progress.py`; `frontend/src/shared/components/` (Icon, PdfProgress, `postPdfWithProgress`, `usePdfProgress`, UsageHint); `frontend/src/shared/styles/global.css`; `frontend/src/app/SiteChrome.tsx`.
- **Wiring a new backend tool** in `backend/app/__init__.py` takes three things: register the blueprint, call its `cleanup_stale_requests` both at startup and in `before_request`, and add its path to the 413 error handler.
- **Exception:** Scan to PDF has no folders of its own. It is JPG to PDF's page in `mode="scan"`, using the `/api/jpg-to-pdf` endpoint.
- **Wiring a new frontend tool** in `frontend/src/app/App.tsx`: add a lazy import and a branch in the `activeTool` chain. Then add its catalog entry.
- **Limits:** usually 25 MB per PDF and 100 MB per request (`MAX_CONTENT_LENGTH` is 101 MB). The frontend validates, but the backend must validate independently.
- **Tests** use Flask's `create_app().test_client()` and generate PDFs in memory with `pypdf`. Cover success plus the important failure cases (encrypted, invalid, oversized, bad options).

## Definition of done for a tool or change

1. It follows the choose → select → preview/options → process → download flow, with empty, progress, success, and error states. It works with the keyboard, a screen reader, and narrow screens without horizontal scrolling.
2. Backend validation, temp-file cleanup, and output naming are in place, with tests.
3. FEATURES.md gets or updates the tool's section, the catalog entry is updated, and the TODO.md item moves to **Done**.
4. **DESIGN.md gets a dated change-log entry** (newest first). If the scope changed, note "at the user's request". Also update the architecture bullet for any new technical approach.

## Git workflow

- **Never run a git command that changes anything (commit, push, merge, branch, tag, stash, reset, and so on) unless the user asks for it.** You may ask whether to do it once work is finished, but wait for the user's explicit yes. Read-only commands such as `status`, `log`, and `diff` are fine.
- When the user asks, work directly on `main` and push straight to `origin/main`. Do not create branches or pull requests unless asked. (The user changed this on 2026-12-19; PRs #1–#18 used feature branches, which have since been deleted.)
- Commit only after the tests and type-check pass, one commit per finished change.
- Commit messages are short conventional commits: `feat: add Sign PDF tool`, `fix: ...`, `docs: ...`.

## Gotchas

- Restart the Flask server after backend changes before testing manually, especially for PDF to Word.
- `local-test-files/` (git-ignored) holds sample PDFs for manual testing. Never commit them.
- Progress state lives inside the Flask process. Multiple workers would need worker affinity or a shared store.
- Compress PDF has older job endpoints (`jobs.py`) alongside the shared progress path. Keep both working unless told otherwise.
