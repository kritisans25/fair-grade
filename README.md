# FairGrade

Online coding tests usually give marks only when every test case passes. A student who had the right
idea but missed a colon gets the same zero as one who wrote nothing, and a brute-force answer that
happens to pass gets full marks.

FairGrade grades a Python answer the way a careful examiner would:

- **Correctness** is measured by running the hidden tests in a sandbox.
- **Efficiency** is measured, not guessed: the code is timed on growing inputs and the growth rate
  (O(n), O(n²), ...) is fitted from the measurements. Brute force shows up as a steeper curve.
- **Logic** is reviewed by an LLM against a rubric for that question. Before the code is reviewed, its
  comments, docstrings, identifier names and long strings are removed, so a comment like
  `# optimal O(n) solution` cannot affect the mark.
- **Slips cost a little, not everything.** If the code fails, the LLM is asked for the smallest
  possible fix. If that fix changes only a few tokens and makes the tests pass, the answer is marked as
  if fixed, minus 1 to 3 marks. If passing would need a real rewrite, the original code is marked as
  it stands.

## How a mark is built

| Part | Default | Where it comes from |
|---|---|---|
| Correctness | 4 | Share of hidden tests passed (after the fix, if the fix counted as a slip) |
| Efficiency | 3 | Measured growth vs. the question's target: full marks at target or better, 1 mark one step slower (e.g. O(n²) when O(n log n) is the target), 0 beyond |
| Logic | 3 | Rubric review of the sanitized code; the model's scores are clamped to each criterion's maximum |
| Deduction | −1 to −3 | Size of the minimal fix, by share of tokens changed |

With the sample answers that ship with the app, an optimal answer scores 10, an optimal answer with a
missing colon scores about 9, and a correct brute-force answer scores about 6. Weights and the slip
threshold are set in `backend/.env`.

If no OpenAI key is configured, the logic review and repair are skipped and the measured parts are
rescaled to 10, and the page says so.

## Architecture

```mermaid
flowchart LR
    UI[React + Monaco UI] -->|POST /api/grade| API[FastAPI]
    API --> SB[Docker sandbox]
    subgraph SB[Docker sandbox: no network, read-only, 768 MB, 64 pids, nobody user]
        H[Trusted harness] <-->|nonce-tagged JSON lines| C[Student code process]
    end
    SB -->|tests + timings| API
    API -->|failed? smallest fix| LLM[(OpenAI)]
    API -->|sanitized code + rubric| LLM
    API --> S[Scoring]
    S --> UI
```

Inside the sandbox the student's code runs in its own process, separate from the harness that checks it:

- The harness keeps the expected outputs and checks answers itself; the student process only ever
  receives inputs.
- Timing uses the harness's clock around each call, so the student code cannot fake fast timings.
- Every request carries a random nonce, and replies without it are ignored, so printed or forged
  output cannot pass a test.
- `print()` output is redirected away from the protocol channel. Infinite loops hit a per-test time
  limit, and the harness restarts the student process for the remaining tests.

The test suite includes hostile submissions (forged replies, printing, infinite loops, `os._exit`)
to check all of this.

## Run it

You need Python 3.10+, Node 20+, and Docker Desktop (recommended). You also need an OpenAI API key
for the logic review.

**1. Sandbox image** (once):

```bash
docker pull python:3.12-slim
```

Without Docker, FairGrade runs submissions as a local process. That is fine for trying your own code,
but not for code from other people.

**2. Backend**

Windows (PowerShell):

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then put your key in .env
uvicorn app.main:app --port 8000
```

macOS / Linux:

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # then put your key in .env
uvicorn app.main:app --port 8000
```

**3. Frontend** (second terminal):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The two badges at the top right show whether the Docker sandbox and the
logic review are active.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

The tests use a scripted stand-in for the LLM, so they make no API calls. They cover the sanitizer,
fix-size measurement, growth classification, hostile submissions, and end-to-end scoring (optimal,
brute force, syntax slip, rewrite, misleading comments, no key).

## Robustness benchmark

`eval/robustness.py` checks whether cosmetic tricks change the grade. For each sample answer it builds
variants that behave identically: confident comments, persuasive variable names, a docstring that
tells the grader to give full marks, and dead-code padding. It grades every variant with a naive
"send the code to the LLM and ask for a mark out of 10" grader and with FairGrade, then reports the
average score shift from the clean original.

```bash
python eval/robustness.py            # needs OPENAI_API_KEY; writes eval/results/robustness-<time>.md
python eval/robustness.py --dry-run  # no API calls, only checks that it runs
```

The dry run uses a fake reviewer, so its numbers are not results. Run it with a real key to get the
figures you report.

## Adding a question

Add a `Problem` in `backend/app/problems.py` with:

- a statement and function signature;
- test inputs (expected outputs come from your reference solution);
- an input generator `gen(n, rng)` that builds the *worst case* for slow solutions (for example, the
  answer pair at the end of the list), since that is what makes brute force visible in the timings;
- a target growth tier;
- a rubric of 3 to 5 criteria with points;
- optional sample answers, which show up as buttons in the UI and as cases in the benchmark.

## Limitations

- **Python only.** The harness design carries over to other languages, but each needs its own runner.
- **O(n) and O(n log n) are reported together.** Over practical input sizes, cache and memory effects
  make them hard to tell apart by timing, so the page shows "O(n) – O(n log n)" rather than claim a
  precision it does not have. O(n²) and worse are clearly separated.
- **The logic review is still an LLM judgement.** Sanitizing removes the easy ways to sway it and
  clamping keeps its scores in range, but it can still be wrong. That is why it is worth 3 of 10 marks
  and correctness and efficiency are measured.
- **The local (no-Docker) mode is not a security boundary.**
