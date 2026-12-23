# FairGrade: rules for coding agents

Project: FairGrade, an online-assessment platform that grades code fairly.
Backend: FastAPI in backend/app (Python 3.10+). Frontend: React + TypeScript + Vite in frontend/.
Grading engine: backend/app/grader (sandbox.py, runtime/harness.py, runtime/child.py,
complexity.py, sanitize.py, diffing.py, llm.py, pipeline.py). Read these before changing grading.
I work on Windows with PowerShell.

Workflow for every task
1. Explore first: read the files involved and summarise how they work now.
2. Plan: list the files you will change or add and the checks you will run. Wait for my OK.
3. Implement in small steps. Keep each change as small as the task allows.
4. Verify: run the checks named in the task and paste their real output. Never say a task is
   done without that output. If a check fails, fix it or tell me plainly what is still broken.

Always-on checks
- Backend tests: cd backend; python -m pytest -q   (must stay green; add tests for new code)
- Frontend: cd frontend; npm run build; npx oxlint src   (no errors)

Hard rules
- Do not change the scoring rules (weights, slip penalty, efficiency tiers, sanitizing before
  the logic review) unless the task says so.
- Student code only ever runs through backend/app/grader/sandbox.py. Never exec or import it
  in the API process.
- The harness keeps expected outputs and owns the timing clock; student code never receives
  expected outputs and never runs in the harness process.
- Never print, log, commit or hard-code secrets. API keys come from backend/.env only.
- Tests must not call the real OpenAI API. Use the FakeModel pattern in backend/tests.
- Ask before anything irreversible: deleting data or files you did not create, dropping tables,
  rewriting git history, or adding a paid service.
- Do not commit or push. I commit myself. Never add co-author trailers or "generated with" lines
  anywhere in the repo.
- No new dependency without saying why and adding it to requirements.txt or package.json.