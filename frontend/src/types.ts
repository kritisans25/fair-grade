export interface Sample {
  name: string
  code: string
}

export interface Problem {
  id: string
  title: string
  difficulty: string
  statement: string
  signature: string
  starter: string
  target: string
  samples: Sample[]
  test_count: number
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
  problem_id: string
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
