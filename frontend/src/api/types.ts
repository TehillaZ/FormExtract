export type Confidence = 'high' | 'medium' | 'low'

export interface Field {
  value: string | null
  raw_text: string | null
  confidence: Confidence
  source: string | null
  reasons: string[]
}

export interface Correction {
  field: string
  old_value: string | null
  new_value: string | null
  at: string
}

export interface CommitmentRecord {
  id: string
  document_id: string | null
  page_numbers: number[]
  page_ids: string[]
  template: string | null
  provider: string | null
  first_name: Field
  last_name: Field
  id_number: Field
  central_numbers: Field[]
  received_date: Field
  sender: Field
  commitment_numbers: Field[]
  status: 'pending' | 'approved'
  approved_at: string | null
  corrections: Correction[]
  duplicate_warnings: string[]
  suggestions: Suggestion[]
}

/** A fix proposed from earlier corrections of the same mistake. Only an offer: a person decides. */
export interface Suggestion {
  field: string
  current: string | null
  suggested: string | null
  times: number                       // earlier corrections that agree
  total: number                       // earlier corrections of this reading at all
  sender: string | null
  examples: { old: string | null; new: string | null; at: string }[]
}

/** A page that has no record yet: waiting, being read, or failed. Its image can already be viewed. */
export interface ActivePage {
  id: string
  document_id: string
  filename: string
  page_number: number
  status: 'pending' | 'processing' | 'error'
  error: string | null
}

export interface PageStatus {
  id: string
  page_number: number
  status: 'pending' | 'processing' | 'ready' | 'error'
  error: string | null
  record_id: string | null
}

export interface DocumentStatus {
  id: string
  filename: string
  duplicate: boolean
  done: boolean
  pages: PageStatus[]
}

export interface ApproveCleanResult {
  approved: string[]
  skipped_duplicates: string[]
}

/** What a PATCH accepts: a text per scalar field, a list per list field. */
export type FieldChanges = Record<string, string | string[] | null>

export interface FieldResult {
  pages: number
  correct: number
  flagged: number
  silent_errors: number   // wrong and not flagged
}

export interface EvaluationReport {
  tag: string
  provider: string
  model: string
  prompt_id: string
  oriented: boolean
  checksum_mode: string
  split: 'dev' | 'test' | 'all'
  created_at: string
  pages_scored: number
  pages_failed: number
  pages: string[]     // which pages were scored; empty for reports written before this was recorded
  fields: Record<string, FieldResult>
}

export interface EvaluationOverview {
  reports: EvaluationReport[]
  pages: number       // pages with a hand-verified answer
  dev_pages: number
  test_pages: number
}

/** One kind of repeated mistake: people kept fixing the same field on the same sender's forms. */
export interface CorrectionGroup {
  field: string
  sender: string | null
  template: string | null
  count: number
  unflagged: number                 // corrections of values the system had shown as certain
  sources: Record<string, number>   // how the wrong value appeared: handwritten, printed, ...
  examples: { old: string | null; new: string | null }[]
  last_at: string
}

export type Role = 'user' | 'developer' | 'demo'
