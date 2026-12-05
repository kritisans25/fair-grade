import { useEffect, useMemo, useState } from 'react'
import Editor from '@monaco-editor/react'
import * as api from './api'
import type { GradeResult, Health, Problem } from './types'
import Result from './Result'

export default function App() {
  const [problems, setProblems] = useState<Problem[]>([])
  const [health, setHealth] = useState<Health | null>(null)
  const [problemId, setProblemId] = useState<string>('')
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [result, setResult] = useState<GradeResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([api.getProblems(), api.getHealth()])
      .then(([ps, h]) => {
        setProblems(ps)
        setHealth(h)
        setProblemId(ps[0]?.id ?? '')
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  useEffect(() => {
    if (!busy) return
    const started = Date.now()
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 250)
    return () => clearInterval(t)
  }, [busy])

  const problem = useMemo(() => problems.find((p) => p.id === problemId), [problems, problemId])
  const code = problem ? drafts[problem.id] ?? problem.starter : ''

  const setCode = (value: string) => problem && setDrafts((d) => ({ ...d, [problem.id]: value }))

  const choose = (id: string) => {
    setProblemId(id)
    setResult(null)
    setError(null)
  }

  const submit = async () => {
    if (!problem || busy) return
    setBusy(true)
    setElapsed(0)
    setError(null)
    try {
      setResult(await api.grade(problem.id, code))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <header className="masthead">
        <div className="brand">
          <span className="wordmark">FairGrade</span>
          <span className="tagline">Marks for the reasoning, not only for passing every test.</span>
        </div>
        {health && (
          <div className="status" aria-label="Grader status">
            <span className={health.sandbox === 'docker' ? 'ok' : 'warn'}>
              {health.sandbox === 'docker' ? 'Docker sandbox' : 'Local run (no Docker)'}
            </span>
            <span className={health.llm ? 'ok' : 'warn'}>
              {health.llm ? `Logic review: ${health.model}` : 'Logic review off: add OPENAI_API_KEY'}
            </span>
          </div>
        )}
      </header>

      <main className="desk">
        <section className="paper question" aria-label="Question and answer">
          <nav className="tabs" aria-label="Problems">
            {problems.map((p) => (
              <button
                key={p.id}
                className={p.id === problemId ? 'tab active' : 'tab'}
                onClick={() => choose(p.id)}
                aria-pressed={p.id === problemId}
              >
                {p.title}
              </button>
            ))}
          </nav>

          {problem && (
            <>
              <div className="prompt">
                <h1>{problem.title}</h1>
                <p className="meta">
                  {problem.difficulty}, {problem.test_count} tests, target {problem.target} or better
                </p>
                <p className="statement">{renderInlineCode(problem.statement)}</p>
                <code className="signature">{problem.signature}</code>
              </div>

              <div className="samples">
                <span>Try a sample answer:</span>
                {problem.samples.map((s) => (
                  <button key={s.name} className="chip" onClick={() => { setCode(s.code); setResult(null) }}>
                    {s.name}
                  </button>
                ))}
                <button className="chip quiet" onClick={() => { setCode(problem.starter); setResult(null) }}>
                  Clear
                </button>
              </div>

              <div className="editor">
                <Editor
                  height="100%"
                  language="python"
                  value={code}
                  onChange={(v) => setCode(v ?? '')}
                  options={{
                    fontFamily: "'JetBrains Mono', monospace",
                    fontSize: 14,
                    minimap: { enabled: false },
                    scrollBeyondLastLine: false,
                    tabSize: 4,
                    renderLineHighlight: 'none',
                    padding: { top: 12 },
                  }}
                />
              </div>

              <div className="actions">
                <button className="grade" onClick={submit} disabled={busy}>
                  {busy ? `Marking… ${elapsed}s` : 'Grade my answer'}
                </button>
                <span className="hint">Runs your code in a sandbox, times it, then reviews the logic.</span>
              </div>
            </>
          )}
        </section>

        <section className="paper script" aria-label="Marked script" aria-live="polite">
          {error && <div className="error" role="alert">{error}</div>}
          {!error && !result && !busy && <Empty />}
          {busy && <Marking elapsed={elapsed} />}
          {result && !busy && <Result result={result} />}
        </section>
      </main>
    </div>
  )
}

function renderInlineCode(text: string) {
  return text.split(/(`[^`]+`)/g).map((part, i) =>
    part.startsWith('`') ? <code key={i}>{part.slice(1, -1)}</code> : part,
  )
}

function Empty() {
  return (
    <div className="empty">
      <p className="hand">Nothing to mark yet.</p>
      <p>
        Write an answer or load a sample, then grade it. You get marks for correctness, for how the
        running time grows, and for the approach itself, with a small deduction for slips like a missing
        colon instead of a zero.
      </p>
    </div>
  )
}

function Marking({ elapsed }: { elapsed: number }) {
  const steps = ['Run the tests', 'Time it on growing inputs', 'Find the smallest fix, if it fails', 'Review the approach with comments and names stripped']
  return (
    <div className="marking">
      <p className="hand">Marking… {elapsed}s</p>
      <ul>
        {steps.map((s) => <li key={s}>{s}</li>)}
      </ul>
      <p className="hint">Usually 10 to 30 seconds.</p>
    </div>
  )
}
