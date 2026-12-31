import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import Editor from '@monaco-editor/react'
import * as api from '../api'
import Result from '../Result'
import { LANGUAGE_LABELS, SUPPORTED_LANGUAGES, isAnyStarter, starterForLanguage } from '../starters'
import type { GradeResult, QuestionDetail } from '../types'

export default function QuestionTry({ onUnauthorized }: { onUnauthorized: () => void }) {
  const { id } = useParams<{ id: string }>()
  return <QuestionTryInner key={id ?? ''} id={id ?? ''} onUnauthorized={onUnauthorized} />
}

function QuestionTryInner({ id, onUnauthorized }: { id: string; onUnauthorized: () => void }) {
  const [question, setQuestion] = useState<QuestionDetail | null>(null)
  const [loading, setLoading] = useState(Boolean(id))
  const [notFound, setNotFound] = useState(false)
  const [language, setLanguage] = useState<string>('python')
  const [draft, setDraft] = useState<string>('')
  const [result, setResult] = useState<GradeResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!id) return
    let active = true
    api.getQuestion(id)
      .then((q) => {
        if (!active) return
        setQuestion(q)
        setDraft(q.starter)
      })
      .catch((err: unknown) => {
        if (!active) return
        if (err instanceof api.ApiError && err.status === 401) {
          onUnauthorized()
          return
        }
        if (err instanceof api.ApiError && err.status === 404) {
          setNotFound(true)
          return
        }
        setError((err as Error).message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [id, onUnauthorized])

  useEffect(() => {
    if (!busy) return
    const started = Date.now()
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 250)
    return () => clearInterval(t)
  }, [busy])

  const submit = async () => {
    if (!question || busy) return
    setBusy(true)
    setElapsed(0)
    setError(null)
    try {
      setResult(await api.tryQuestion(question.id, draft, language))
    } catch (err: unknown) {
      if (err instanceof api.ApiError && err.status === 401) {
        onUnauthorized()
        return
      }
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (loading) {
    return (
      <main className="questions-wrap">
        <section className="paper questions-sheet">
          <p className="lede">Loading question…</p>
        </section>
      </main>
    )
  }

  if (notFound || !question) {
    return (
      <main className="questions-wrap">
        <section className="paper questions-sheet">
          <h1>Question not found</h1>
          <p className="lede">{error ?? 'This question does not exist or belongs to another recruiter.'}</p>
          <Link to="/questions" className="q-open">← Back to My questions</Link>
        </section>
      </main>
    )
  }

  return (
    <main className="desk">
      <section className="paper question" aria-label="Try this question">
        <div className="question-bar">
          <Link to="/questions" className="back-link">← My questions</Link>
          <div className="row-actions">
            <Link to={`/questions/${question.id}/review`} className="back-link">Review &amp; gates</Link>
            <span className={`badge status-${question.status}`}>{question.status}</span>
          </div>
        </div>

        <div className="prompt">
          <h1>{question.title}</h1>
          <p className="meta">
            {question.difficulty}, {question.test_count} tests, target {question.target} or better
          </p>
          <p className="statement">{renderInlineCode(question.statement)}</p>
          {question.constraints && (
            <p className="constraints"><strong>Constraints:</strong> <code>{question.constraints}</code></p>
          )}
          <pre className="signature">{`Input:\n${question.input_format}\nOutput: ${question.output_format}`}</pre>
        </div>

        <div className="samples">
          <label className="lang-picker">
            Language
            <select
              value={language}
              onChange={(e) => {
                const nextLang = e.target.value
                setLanguage(nextLang)
                setResult(null)
                if (isAnyStarter(draft, question.starter)) {
                  setDraft(starterForLanguage(nextLang, question.starter))
                }
              }}
            >
              {SUPPORTED_LANGUAGES.map((lang) => (
                <option key={lang} value={lang}>{LANGUAGE_LABELS[lang] ?? lang}</option>
              ))}
            </select>
          </label>
          <span>Try a sample answer:</span>
          {question.samples.map((s) => (
            <button
              key={s.name}
              className="chip"
              onClick={() => {
                setLanguage(s.language ?? 'python')
                setDraft(s.code)
                setResult(null)
              }}
            >
              {s.name}
            </button>
          ))}
          <button
            className="chip quiet"
            onClick={() => {
              setDraft(starterForLanguage(language, question.starter))
              setResult(null)
            }}
          >
            Clear
          </button>
        </div>

        <div className="editor">
          <Editor
            height="100%"
            language={language}
            value={draft}
            onChange={(v) => setDraft(v ?? '')}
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
            {busy ? `Marking… ${elapsed}s` : 'Try this question'}
          </button>
          <span className="hint">Runs your code in a sandbox, times it, then reviews the logic.</span>
        </div>
      </section>

      <section className="paper script" aria-label="Marked script" aria-live="polite">
        {error && <div className="error" role="alert">{error}</div>}
        {!error && !result && !busy && <Empty />}
        {busy && <Marking elapsed={elapsed} />}
        {result && !busy && <Result result={result} />}
      </section>
    </main>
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
  const steps = [
    'Run the tests',
    'Time it on growing inputs',
    'Find the smallest fix, if it fails',
    'Review the approach with comments and names stripped',
  ]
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
