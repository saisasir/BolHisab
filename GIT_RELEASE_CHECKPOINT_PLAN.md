# BolHisab — Git Release Checkpoint Plan (Revised)

**Target Branch:** `round3-stabilisation` (current HEAD: `640e8bc`)  
**Proposed Release Tag:** `v0.5.0-phase5-demo` (annotated tag, local only — do **not** push to GitHub without separate approval)  
**Precondition:** Explicit user approval to execute the steps below.

---

## Step 1 — Verify & Remove Temporary Artifacts

### Observed Inspection Results
- `debug.log` (810 bytes) and `frontend/debug.log` (23,256 bytes) contain Chromium `dns_config_service_win.cc` DNS-config warning lines (`Failed to read DnsConfig.`) and no application/project data.
- `thumbnail.jpg` (503,607 bytes) has zero code or documentation references in `README.md`, `frontend/index.html`, `frontend/src/`, or `backend/` (it is an unused standalone promotional banner image).

### Safe Removal Commands (after final confirmation)
```powershell
# Re-verify no references to thumbnail.jpg in app/docs before removal
Select-String -Path README.md, frontend\index.html, frontend\src\*.jsx, frontend\src\*.js -Pattern "thumbnail\.jpg"

# Remove confirmed temporary logs and unused banner image
Remove-Item -Force debug.log, frontend\debug.log, thumbnail.jpg
```

---

## Step 2 — Preserve Updated E2E Screenshots & Review Diffs

- **Preserve** all six modified screenshots in `.kiro/specs/round3-stabilisation-core-feature/screenshots/`:
  - `main-1440.png`, `main-375.png`, `main-768.png`
  - `review-1440.png`, `review-375.png`, `review-768.png`
- **Do NOT** run `git checkout`, `git restore`, or any command that discards their modifications.
- **Review before staging:** Visually inspect the six PNGs (or compare size/timestamps) to confirm they accurately represent the current UI. Include them in the explicit `git add` list only once verified.

---

## Step 3 — Leave Probe Utilities Untouched & Excluded from Release

- Leave `frontend/e2e/probe-buttons.spec.js` and `frontend/probe.config.js` untouched on disk (do **not** delete them and do **not** stage or commit them).
- Because Step 5 uses explicit file/directory staging instead of `git add -A`, both files remain untracked and excluded from the release commit until separately approved.

---

## Step 4 — Update Ignore Configuration (`.gitignore` & `backend/.dockerignore`)

### 1. Root `.gitignore` additions
Append:
```gitignore
*.log
.mypy_cache/
.ruff_cache/
.hypothesis/
.benchmarks/
```
- **Effect:** Prevents future Playwright/Chromium `debug.log` files, `mypy` type-check caches, `ruff` lint caches, Hypothesis property-test databases, and pytest-benchmark outputs from appearing as untracked files or being accidentally committed.

### 2. New `backend/.dockerignore`
Create `backend/.dockerignore`:
```text
.venv
__pycache__
*.pyc
.pytest_cache
.mypy_cache
.ruff_cache
.hypothesis
.benchmarks
.env
*.db
*.log
```
- **Effect:** Shrinks the `docker compose build backend` build context and prevents local virtualenvs, SQLite databases, logs, caches, or `.env` secrets on the host from ever being copied into the backend Docker image.

---

## Step 5 — Explicit Staging & Pre-Commit Safety Checks

**Do NOT run `git add -A`.** Stage only the reviewed Phase 1–5 source, migration, test, ignore, and documentation paths explicitly (adding the `.kiro` screenshots only after Step 2 visual review confirms they match the current UI):

```powershell
# 1. Root configuration, ignore files, and documentation
git add .env.example .gitignore docker-compose.yml requirements.txt README.md `
  CODEBASE_AUDIT.md FEATURE_GAP_ANALYSIS.md TARGET_ARCHITECTURE.md IMPLEMENTATION_ROADMAP.md `
  PHASE_1_IMPLEMENTATION_REPORT.md PHASE_1_1_HARDENING_REPORT.md `
  PHASE_2_IMPLEMENTATION_REPORT.md PHASE_2_1_VERIFICATION_REPORT.md `
  PHASE_3_IMPLEMENTATION_REPORT.md PHASE_3_1_VERIFICATION_REPORT.md `
  PHASE_4_IMPLEMENTATION_PLAN.md PHASE_4_PLAN_REVIEW_REPORT.md PHASE_4_IMPLEMENTATION_REPORT.md `
  PHASE_4_1_VERIFICATION_REPORT.md PHASE_4_2_STABILIZATION_REPORT.md `
  PHASE_4_3_E2E_VERIFICATION_REPORT.md PHASE_4_4_E2E_HARDENING_REPORT.md `
  PHASE_5_PARTIAL_RETURNS_PLAN.md PHASE_5_PLAN_REVIEW_REPORT.md PHASE_5_IMPLEMENTATION_REPORT.md `
  PHASE_5_CLOSURE_AUDIT.md BOLHISAB_RELEASE_READINESS_PLAN.md `
  GIT_RELEASE_READINESS_AUDIT.md GIT_RELEASE_CHECKPOINT_PLAN.md

# 2. Backend source, migrations, dockerignore, and tests
git add backend\.dockerignore backend\alembic.ini backend\alembic `
  backend\app backend\requirements.txt backend\ruff.toml backend\tests

# 3. Frontend source, unit tests, maintained E2E, live E2E, and E2E runner
git add frontend\eslint.config.js frontend\package.json frontend\package-lock.json `
  frontend\playwright.config.js frontend\playwright.live.config.js frontend\scripts\run-e2e.mjs `
  frontend\src frontend\e2e\layout.spec.js frontend\e2e\phase1-flows.spec.js `
  frontend\e2e\phase2-flows.spec.js frontend\e2e-live

# 4. Reviewed E2E screenshots (only after confirming they reflect current UI)
git add .kiro\specs\round3-stabilisation-core-feature\screenshots\
```

### Mandatory Pre-Commit Verification
```powershell
git diff --cached --stat
git diff --cached --name-only

# Fail-closed check: must return NO matches for secrets, DBs, logs, venvs, or probe files
git diff --cached --name-only | Select-String -Pattern "(\.env($|\.)|\.db$|\.sqlite|\.log$|\.venv|node_modules/|probe-buttons|probe\.config)"
```
Ensure the final `Select-String` returns **empty** (exit code 1 / zero matches) before running `git commit`.

---

## Step 6 — Create Local Release Checkpoint Commit & Tag (No Push)

```powershell
git commit -m "Complete Phases 1-5: modular backend, multi-store RBAC, customers, inventory, POS billing, and partial returns"
git tag -a v0.5.0-phase5-demo -m "BolHisab Phase 5 closure & hackathon demo checkpoint (108 backend, 116 frontend, 11 mocked E2E, 2 live E2E passing)"
```

**Do NOT run `git push` without separate explicit approval.**

---

## Step 7 — Expected Final Local State

- **Branch:** `round3-stabilisation` (1 clean checkpoint commit ahead of `origin/round3-stabilisation` `640e8bc`).
- **Tag:** `v0.5.0-phase5-demo` created locally on the checkpoint commit.
- **Remaining untracked local files (by design):** `frontend/e2e/probe-buttons.spec.js` and `frontend/probe.config.js` remain untouched and unstaged until separately approved.
