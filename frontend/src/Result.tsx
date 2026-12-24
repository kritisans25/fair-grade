import type { GradeResult, TestResult } from './types'
import GrowthChart from './GrowthChart'

const fmt = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1))

export default function Result({ result }: { result: GradeResult }) {
  const { breakdown: b, repair, logic, complexity } = result
  const tests = result.fixed_tests ?? result.tests

  return (
    <article className="result">
      <div className="cover">
        <div className="score" aria-label={`Score ${result.score} out of ${result.max_score}`}>
          <svg viewBox="0 0 220 120" aria-hidden="true" className="ring">
            <path d="M28 64c-6-30 40-52 92-50 52 2 84 22 80 50-4 30-48 46-98 44C52 106 34 92 28 64c-2-10 4-22 14-30" />
          </svg>
          <span className="hand big">{fmt(result.score)}<small>/{fmt(result.max_score)}</small></span>
        </div>
        <div className="verdict">
          <h2>{result.verdict}</h2>
          {logic.available && logic.summary && <p>{logic.summary}</p>}
        </div>
      </div>

      <table className="tally">
        <caption className="sr-only">Mark breakdown</caption>
        <tbody>
          <Row label="Correctness" part={b.correctness} />
          <Row label="Efficiency" part={b.efficiency} />
          <Row label="Logic" part={b.logic} />
          {b.penalty.score !== null && b.penalty.score < 0 && (
            <tr className="deduction">
              <th scope="row">Deduction</th>
              <td className="why">{b.penalty.detail}</td>
              <td className="mark hand">{fmt(b.penalty.score)}</td>
            </tr>
          )}
        </tbody>
      </table>

      {result.notes.map((n) => <p key={n} className="note">{n}</p>)}

      {result.fatal && !repair.minor && (
        <Section title="Why it didn't run">
          <pre className="err">{result.fatal.error}</pre>
        </Section>
      )}

      {repair.attempted && repair.diff && (
        <Section title={repair.minor ? 'The smallest fix' : 'What it would take to pass'}>
          <p className="lede">
            {repair.minor
              ? `Changing ${repair.changed_tokens} of ${repair.total_tokens} tokens makes it pass ${pct(repair.fixed_pass_ratio)} of tests, so it was marked as written with the fix applied, minus ${repair.penalty}.`
              : `A fix changed ${pct(repair.ratio)} of the code. That is more than a slip, so the original code was marked as it stands.`}
          </p>
          <Diff text={repair.diff} />
        </Section>
      )}
      {repair.error && <p className="note">Couldn't attempt a repair: {repair.error}</p>}

      <Section title={`Tests ${result.fixed_tests ? '(after the fix)' : ''}`}>
        <TestList tests={tests} />
      </Section>

      {complexity && (() => {
        const effScore = b.efficiency.score
        const tier = complexity.tier
        const agrees = effScore !== null && tier !== null && ((effScore === 3 && tier <= 2) || (effScore < 3 && tier >= 3))
        const showGrowth = complexity.confidence !== 'low' && agrees
        return (
          <Section title="How the running time grows">
            <p className="lede">
              {b.efficiency.detail}
              {showGrowth && (
                <> Estimated growth: <strong>{complexity.label}</strong>{complexity.slope != null && ` (slope ${complexity.slope} on a log-log plot)`}.</>
              )}
            </p>
            <GrowthChart points={complexity.points} />
          </Section>
        )
      })()}

      {logic.available && logic.criteria && (
        <Section title="Logic review">
          <p className="lede">Approach: {logic.approach}</p>
          <ul className="criteria">
            {logic.criteria.map((c) => (
              <li key={c.id}>
                <span className="mark hand">{fmt(c.score)}/{c.max}</span>
                <div>
                  <p className="crit">{c.description}</p>
                  <p className="reason">{c.reason}</p>
                </div>
              </li>
            ))}
          </ul>
          {logic.sanitized_code && (
            <details>
              <summary>What the reviewer saw (comments and names stripped)</summary>
              <pre className="code">{logic.sanitized_code}</pre>
            </details>
          )}
        </Section>
      )}
      {!logic.available && logic.error && <p className="note">Logic review failed: {logic.error}</p>}

      <p className="footer-meta">
        Marked in {result.elapsed_s}s, {result.sandbox === 'docker' ? 'inside a Docker sandbox' : 'as a local process'}.
      </p>
    </article>
  )
}

function Row({ label, part }: { label: string; part: { score: number | null; max?: number; detail: string } }) {
  return (
    <tr>
      <th scope="row">{label}</th>
      <td className="why">{part.detail}</td>
      <td className="mark hand">{part.score === null ? '–' : fmt(part.score)}<small>/{fmt(part.max ?? 0)}</small></td>
    </tr>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="block">
      <h3>{title}</h3>
      {children}
    </section>
  )
}

function TestList({ tests }: { tests: TestResult[] }) {
  if (!tests.length) return <p className="lede">No tests ran.</p>
  const passed = tests.filter((t) => t.passed).length
  return (
    <>
      <p className="lede">{passed} of {tests.length} pass.</p>
      <ol className="tests">
        {tests.map((t) => (
          <li key={t.name} className={t.passed ? 'pass' : 'fail'}>
            <span className="hand tick" aria-label={t.passed ? 'passed' : 'failed'}>{t.passed ? '✓' : '✗'}</span>
            <div className="io">
              <div><span className="io-label">input</span> <code className="io-text">{t.input || '(empty)'}</code></div>
              <div><span className="io-label">expected</span> <code className="io-text">{t.expected || '(empty)'}</code></div>
            </div>
            {!t.passed && (
              <span className="miss">
                {t.error ? t.error : <>got <code className="io-text">{t.got || '(empty)'}</code></>}
              </span>
            )}
          </li>
        ))}
      </ol>
    </>
  )
}

function Diff({ text }: { text: string }) {
  const lines = text.split('\n').filter((l) => !l.startsWith('---') && !l.startsWith('+++'))
  return (
    <pre className="diff">
      {lines.map((l, i) => (
        <span key={i} className={l.startsWith('+') ? 'add' : l.startsWith('-') ? 'del' : l.startsWith('@@') ? 'hunk' : ''}>
          {l}{'\n'}
        </span>
      ))}
    </pre>
  )
}

const pct = (v?: number) => `${Math.round((v ?? 0) * 100)}%`
