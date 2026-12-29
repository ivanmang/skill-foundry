/**
 * Skill IR — canonical typed representation of an agent skill (Skills IDE P0).
 *
 * Human-readable `SKILL.md` is a rendered projection of this object.
 * - SEMANTIC fields carry behavior and are verifier-checked (V1–V8).
 * - PRESENTATIONAL fields carry rendering only and may be reworded freely.
 *
 * This file mirrors docs/skill-ir.schema.json (the machine-validatable form).
 */

// ── identity ────────────────────────────────────────────────────────────────
export interface Identity {
  /** SEMANTIC. lowercase-hyphen, ≤64 chars, must match the folder name. */
  name: string;
  /** PRESENTATIONAL. Display title; never affects behavior. */
  title: string;
  /** PRESENTATIONAL metadata — discovery category (skill-foundry extension). */
  category?: string;
}

// ── trigger (Decision 3: keyword → embedding → judge cascade) ───────────────
export type MatchTier = "keyword" | "embedding" | "judge";
export type KeywordMode = "exact" | "normalized";
export type JudgeFallback = "lexical" | "none";

export interface KeywordMatch {
  mode: KeywordMode;
}
export interface EmbeddingMatch {
  model: string;
  threshold: number; // 0..1, default 0.72
}
export interface JudgeMatch {
  fallback: JudgeFallback;
}
export interface Match {
  tier_order: MatchTier[];
  keyword: KeywordMatch;
  embedding: EmbeddingMatch;
  judge: JudgeMatch;
}

export interface Trigger {
  /** tier 1: exact/normalized token match */
  intents: string[];
  /** tier 2: embedding cosine ≥ threshold */
  task_features: string[];
  /** hard negative — any tier hit rejects */
  exclusions: string[];
  match: Match;
}

// ── boundary ────────────────────────────────────────────────────────────────
export interface Boundary {
  not_for: string[];
}

// ── contract ────────────────────────────────────────────────────────────────
export interface Contract {
  inputs: string[];
  outputs: string[];
  preconditions: string[];
  tools: string[];
}

// ── procedure ───────────────────────────────────────────────────────────────
export type ActionKind = "call" | "run" | "read" | "write" | "tool";

export interface Action {
  kind: ActionKind;
  ref: string; // API name | script path | reference path | tool name
}
export interface OnError {
  fallback: string; // step id or named fallback route (V5)
}
export interface Step {
  step: string; // unique step id within the procedure
  action: Action;
  on_error?: OnError;
  terminal?: boolean; // true when the step ends the procedure with no fallback (V5)
}

// ── knowledge (presentational payload) ──────────────────────────────────────
export interface Knowledge {
  references?: string[];
  scripts?: string[];
  assets?: string[];
}

// ── relations (SkillDAG edges) ──────────────────────────────────────────────
export interface Relations {
  similar_to?: string[];
  specializes?: string[];
  composes_with?: string[];
  depends_on?: string[];
}

// ── provenance ──────────────────────────────────────────────────────────────
export type Maturity = "ready" | "draft" | "deprecated";
export type Completeness = "full" | "partial" | "prose-only";

export interface Provenance {
  /** Human-source citation: LRN id, transcript pointer, command log, or checklist/review (V6). */
  source: string;
  maturity: Maturity;
  license?: string;
  completeness?: Completeness; // P0.5 migration marker, default "full"
  origin?: string;
  owner?: string;
  version?: string;
  fingerprint?: string; // sha256 hex
}

// ── the skill ───────────────────────────────────────────────────────────────
export interface SkillIR {
  identity: Identity;
  trigger: Trigger;
  boundary: Boundary;
  contract: Contract;
  procedure: Step[];
  knowledge?: Knowledge;
  relations: Relations;
  provenance: Provenance;
}

// ── semantic/presentational boundary (authoring-time, drives V7) ────────────
export const SEMANTIC_FIELDS = [
  "identity.name",
  "trigger",
  "boundary",
  "contract",
  "procedure",
  "relations",
  "provenance",
] as const;

export const PRESENTATIONAL_FIELDS = ["identity.title", "knowledge"] as const;

/** True when a prose edit targets a semantic region and must surface a semantic diff (V7). */
export function isSemanticField(path: string): boolean {
  return SEMANTIC_FIELDS.some((f) => path === f || path.startsWith(f + "."));
}
