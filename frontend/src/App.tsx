import { useCallback, useEffect, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import * as api from './api'
import AssessmentEdit from './pages/AssessmentEdit'
import AssessmentResults from './pages/AssessmentResults'
import Assessments from './pages/Assessments'
import AttemptDetail from './pages/AttemptDetail'
import CandidateTest from './pages/CandidateTest'
import Login from './pages/Login'
import QuestionNew from './pages/QuestionNew'
import QuestionReview from './pages/QuestionReview'
import QuestionTry from './pages/QuestionTry'
import Questions from './pages/Questions'
import Signup from './pages/Signup'
import type { Health, User } from './types'

export default function App() {
  const location = useLocation()
  const isCandidateRoute = location.pathname.startsWith('/t/')

  if (isCandidateRoute) {
    return (
      <Routes>
        <Route path="/t/:token" element={<CandidateTest />} />
      </Routes>
    )
  }

  return <RecruiterShell />
}

function RecruiterShell() {
  const navigate = useNavigate()
  const [user, setUser] = useState<User | null>(null)
  const [authReady, setAuthReady] = useState(false)
  const [health, setHealth] = useState<Health | null>(null)

  useEffect(() => {
    api.getHealth().then(setHealth).catch(() => {})
    api.me()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setAuthReady(true))
  }, [])

  const handleLogout = async () => {
    await api.logout().catch(() => {})
    setUser(null)
    navigate('/login')
  }

  const handleUnauthorized = useCallback(() => {
    setUser(null)
    navigate('/login')
  }, [navigate])

  return (
    <div className="page">
      <header className="masthead">
        <div className="brand">
          <Link to={user ? '/questions' : '/login'} className="wordmark">FairGrade</Link>
          <span className="tagline">Marks for the reasoning, not only for passing every test.</span>
        </div>
        <div className="status" aria-label="Grader status">
          {health && (
            <>
              <span className={health.sandbox === 'docker' ? 'ok' : 'warn'}>
                {health.sandbox === 'docker' ? 'Docker sandbox' : 'Local run (no Docker)'}
              </span>
              <span className={health.llm ? 'ok' : 'warn'}>
                {health.llm ? `Logic review: ${health.model}` : 'Logic review off: add OPENAI_API_KEY'}
              </span>
            </>
          )}
          {authReady && user && (
            <>
              <Link to="/questions" className="nav-chip">My questions</Link>
              <Link to="/assessments" className="nav-chip">Assessments</Link>
              <span className="user-chip">{user.name}</span>
              <button type="button" className="nav-chip" onClick={handleLogout}>Log out</button>
            </>
          )}
        </div>
      </header>

      {!authReady ? (
        <main className="questions-wrap">
          <section className="paper questions-sheet">
            <p className="lede">Checking session…</p>
          </section>
        </main>
      ) : (
        <Routes>
          <Route
            path="/login"
            element={user ? <Navigate to="/questions" replace /> : <Login onAuth={setUser} />}
          />
          <Route
            path="/signup"
            element={user ? <Navigate to="/questions" replace /> : <Signup onAuth={setUser} />}
          />
          <Route
            path="/questions"
            element={
              user
                ? <Questions onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/questions/new"
            element={
              user
                ? <QuestionNew onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/questions/:id/review"
            element={
              user
                ? <QuestionReview onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/questions/:id"
            element={
              user
                ? <QuestionTry onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/assessments"
            element={
              user
                ? <Assessments onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/assessments/new"
            element={
              user
                ? <AssessmentEdit onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/assessments/:id"
            element={
              user
                ? <AssessmentEdit onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/assessments/:id/results"
            element={
              user
                ? <AssessmentResults onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route
            path="/assessments/:id/attempts/:attemptId"
            element={
              user
                ? <AttemptDetail onUnauthorized={handleUnauthorized} />
                : <Navigate to="/login" replace />
            }
          />
          <Route path="*" element={<Navigate to={user ? '/questions' : '/login'} replace />} />
        </Routes>
      )}
    </div>
  )
}
