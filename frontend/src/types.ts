export interface Sample {
  name: string
  code: string
}

export interface User {
  id: number
  email: string
  name: string
  role: string
  created_at: string
}

export type QuestionStatus = 'draft' | 'verified' | 'published'

export interface QuestionSummary {
  id: number
  title: string
  difficulty: string
  status: QuestionStatus
  target_tier: number
  target: string
  test_count: number
  created_at: string
  updated_at: string
}

export interface TestCase {
  id: number
  question_id: number
  input_text: string
  expected_output: string
  is_sample: boolean
  origin: 'author' | 'generated'
  order: number
}

export interface QuestionDetail extends QuestionSummary {
  statement: string
  input_format: string
  output_format: string
  constraints: string
  starter: string
  checker_kind: 'tokens' | 'float' | 'custom'
  custom_checker: string | null
  generator_source: string
  start_n: number
  max_n: number
  rubric: { id: string; description: string; points: number }[]
  reference_solution: string
  reference_language: string
  samples: Sample[]
  test_cases: TestCase[]
}

export interface TestResult {
  name: string
  input: string
  expected: string
  got: string | null
  error: string | null
  passed: boolean
  ms: number | null
}

export interface Point {
  n: number
  ms: number
}

export interface Complexity {
  tier: number | null
  label: string
  slope?: number | null
  confidence?: string
  note?: string | null
  points: Point[]
}

export interface Criterion {
  id: string
  description: string
  max: number
  score: number
  reason: string
}

export interface Part {
  score: number | null
  max?: number
  detail: string
}

export interface GradeResult {
  problem_id: number | string
  score: number
  max_score: number
  verdict: string
  breakdown: {
    correctness: Part
    efficiency: Part
    logic: Part
    penalty: Part
  }
  tests: TestResult[]
  fixed_tests: TestResult[] | null
  fatal: { kind: string; error: string } | null
  complexity: Complexity | null
  target: string
  repair: {
    needed: boolean
    attempted: boolean
    minor?: boolean
    penalty?: number
    diff?: string
    changes?: string
    ratio?: number
    changed_tokens?: number
    total_tokens?: number
    fixed_pass_ratio?: number
    error?: string
  }
  logic: {
    available: boolean
    criteria?: Criterion[]
    approach?: string
    summary?: string
    sanitized_code?: string
    error?: string
  }
  notes: string[]
  sandbox: string
  elapsed_s: number
}

export interface Health {
  sandbox: 'docker' | 'local' | 'unavailable'
  llm: boolean
  model: string
}
