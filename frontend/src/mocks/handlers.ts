import { http, HttpResponse } from "msw";

import type { components } from "../api/schema";

import quizContent from "../data/quiz_content_v1.json";

const authResponse = {
  user_id: "U001",
  access_token: "mock-access-token",
  token_type: "bearer",
} satisfies components["schemas"]["AuthResponse"];

const sessionDetail = {
  session_id: "S001",
  decision_id: "D001",
  name: "Career decision",
  context_paragraph: "Considering a new opportunity while finishing university.",
  decision_text: "Should I accept the role?",
  options: ["Accept the role", "Decline the role"],
  decision_date: "2026-12-01T10:00:00Z",
  status: "pending",
  reminder_due: false,
  saved_chat: [
    {
      role: "user",
      text: "I am weighing a new opportunity.",
      created_at: "2026-12-01T10:01:00Z",
    },
    {
      role: "system",
      text: "What matters most to you about this choice?",
      created_at: "2026-12-01T10:01:10Z",
    },
  ],
} satisfies components["schemas"]["SessionDetailResponse"];

const sessionSummary = {
  session_id: sessionDetail.session_id,
  decision_id: sessionDetail.decision_id,
  name: sessionDetail.name,
  context_paragraph: sessionDetail.context_paragraph,
  decision_text: sessionDetail.decision_text,
  options: sessionDetail.options,
  decision_date: sessionDetail.decision_date,
  status: sessionDetail.status,
  reminder_due: sessionDetail.reminder_due,
} satisfies components["schemas"]["SessionSummary"];

const profile = {
  traits: [
    { trait_id: "T01", score: 0.68, confidence: 0.7, status: "sufficient", n_observations_used: 3 },
    { trait_id: "T02", score: 0.54, confidence: 0.6, status: "sufficient", n_observations_used: 2 },
    { trait_id: "T03", score: 0.61, confidence: 0.5, status: "sufficient", n_observations_used: 2 },
    { trait_id: "T04", score: 0.73, confidence: 0.7, status: "sufficient", n_observations_used: 4 },
    { trait_id: "T05", score: 0.49, confidence: null, status: "insufficient", n_observations_used: 1 },
    {
      trait_id: "T06",
      states: [
        { trait_id: "T01", value: 0.82, tier: "strong", usable_count: 8, shift_flag: false },
        { trait_id: "T02", value: 0.74, tier: "moderate", usable_count: 7, shift_flag: true },
        { trait_id: "T03", value: null, tier: "hidden", usable_count: 3, shift_flag: false },
        { trait_id: "T04", value: 0.69, tier: "moderate", usable_count: 6, shift_flag: false },
        { trait_id: "T05", value: 0.91, tier: "strong", usable_count: 8, shift_flag: false },
      ],
    },
  ],
  description: "A developing profile shaped by a small number of recorded decisions.",
  evidence_sources: [
    {
      source: "decision",
      text: "I compared the long-term risk and chose the option that feels right.",
      observations: [
        {
          trait_id: "T01",
          score: 0.68,
          confidence: 0.7,
          evidence: ["the option that feels right"],
        },
        {
          trait_id: "T02",
          score: 0.54,
          confidence: 0.6,
          evidence: ["long-term risk"],
        },
        // The same quote as T01, cited by a second trait.
        {
          trait_id: "T03",
          score: 0.61,
          confidence: 0.5,
          evidence: ["the option that feels right"],
        },
        // Partly overlaps T01's quote and fully contains T02's quote.
        {
          trait_id: "T04",
          score: 0.73,
          confidence: 0.65,
          evidence: ["long-term risk and chose the option"],
        },
      ],
    },
    {
      source: "quiz",
      text: "I weigh the risk first.\nI go with what feels right.",
      observations: [
        {
          trait_id: "T02",
          score: 0.5,
          confidence: 0.3,
          evidence: ["I weigh the risk first."],
        },
        {
          trait_id: "T01",
          score: 0.6,
          confidence: 0.3,
          evidence: ["I go with what feels right."],
        },
      ],
    },
  ],
} satisfies components["schemas"]["ProfileResponse"];

const quizSubmissionResponse = {
  quiz_response_id: "QR001",
  observations: [
    {
      trait_id: "T01",
      score: 0.7,
      confidence: 0.3,
      evidence: ["Choose the option that feels right."],
      situational_factor: null,
      context_notes: "",
      source: "quiz",
    },
  ],
} satisfies components["schemas"]["QuizSubmissionResponse"];

const quizResponse = {
  questions: quizContent.questions,
} satisfies components["schemas"]["QuizResponse"];

const chatResponse = {
  user_message: {
    role: "user",
    text: "I value the learning opportunity.",
    created_at: "2026-12-01T10:02:00Z",
  },
  assistant_message: {
    role: "system",
    text: "How does the timing affect your decision?",
    created_at: "2026-12-01T10:02:10Z",
  },
  ready_to_consolidate: false,
} satisfies components["schemas"]["ChatResponse"];

const adviceResponse = {
  pattern: "You are prioritizing growth and learning.",
  tension: "The opportunity competes with your current commitments.",
  options: ["Accept the role", "Decline the role"],
  ranked_options: [
    {
      option: "Accept the role",
      rank: 1,
      justification: "This best matches the stated priority of learning.",
    },
    {
      option: "Decline the role",
      rank: 2,
      justification: "This preserves more time for current commitments.",
    },
  ],
} satisfies components["schemas"]["AdviceResponse"];

const sessionListResponse = {
  sessions: [sessionSummary],
} satisfies components["schemas"]["SessionListResponse"];

const historyResponse = {
  period: "all",
  entries: [
    {
      decision_id: "D001",
      observed_at: "2026-09-12T10:00:00Z",
      trait_id: "T01",
      score: 0.52,
      confidence: 0.35,
    },
    {
      decision_id: "D001",
      observed_at: "2026-09-12T10:00:00Z",
      trait_id: "T02",
      score: 0.47,
      confidence: 0.3,
    },
    {
      decision_id: "D001",
      observed_at: "2026-09-12T10:00:00Z",
      trait_id: "T04",
      score: 0.58,
      confidence: 0.35,
    },
    {
      decision_id: "D002",
      observed_at: "2026-10-05T10:00:00Z",
      trait_id: "T01",
      score: 0.58,
      confidence: 0.5,
    },
    {
      decision_id: "D002",
      observed_at: "2026-10-05T10:00:00Z",
      trait_id: "T02",
      score: 0.5,
      confidence: 0.45,
    },
    {
      decision_id: "D002",
      observed_at: "2026-10-05T10:00:00Z",
      trait_id: "T03",
      score: 0.55,
      confidence: 0.4,
    },
    {
      decision_id: "D002",
      observed_at: "2026-10-05T10:00:00Z",
      trait_id: "T04",
      score: 0.64,
      confidence: 0.5,
    },
    {
      decision_id: "D003",
      observed_at: "2026-11-08T10:00:00Z",
      trait_id: "T01",
      score: 0.63,
      confidence: 0.6,
    },
    {
      decision_id: "D003",
      observed_at: "2026-11-08T10:00:00Z",
      trait_id: "T02",
      score: 0.52,
      confidence: 0.5,
    },
    {
      decision_id: "D003",
      observed_at: "2026-11-08T10:00:00Z",
      trait_id: "T03",
      score: 0.58,
      confidence: 0.45,
    },
    {
      decision_id: "D003",
      observed_at: "2026-11-08T10:00:00Z",
      trait_id: "T04",
      score: 0.69,
      confidence: 0.6,
    },
    {
      decision_id: "D003",
      observed_at: "2026-11-08T10:00:00Z",
      trait_id: "T05",
      score: 0.46,
      confidence: 0.3,
    },
    {
      decision_id: "D004",
      observed_at: "2026-12-01T10:00:00Z",
      trait_id: "T01",
      score: 0.68,
      confidence: 0.7,
    },
    {
      decision_id: "D004",
      observed_at: "2026-12-01T10:00:00Z",
      trait_id: "T02",
      score: 0.54,
      confidence: 0.6,
    },
    {
      decision_id: "D004",
      observed_at: "2026-12-01T10:00:00Z",
      trait_id: "T03",
      score: 0.61,
      confidence: 0.5,
    },
    {
      decision_id: "D004",
      observed_at: "2026-12-01T10:00:00Z",
      trait_id: "T04",
      score: 0.73,
      confidence: 0.7,
    },
    {
      decision_id: "D004",
      observed_at: "2026-12-01T10:00:00Z",
      trait_id: "T05",
      score: 0.49,
      confidence: 0.35,
    },
  ],
} satisfies components["schemas"]["HistoryResponse"];

export const handlers = [
  http.post("/api/auth/register", async ({ request }) => {
    const registration = await request.json();
    if (
      typeof registration !== "object" ||
      registration === null ||
      typeof registration.accepted_privacy_notice !== "boolean"
    ) {
      return HttpResponse.json(
        { detail: "accepted_privacy_notice is required" },
        { status: 422 },
      );
    }
    return HttpResponse.json(authResponse);
  }),
  http.post("/api/auth/login", () => HttpResponse.json(authResponse)),
  http.get("/api/quiz", () => HttpResponse.json(quizResponse)),
  http.post("/api/quiz/answers", () =>
    HttpResponse.json(quizSubmissionResponse),
  ),
  http.post("/api/sessions", () => HttpResponse.json(sessionDetail)),
  http.post("/api/sessions/:sessionId/messages", () =>
    HttpResponse.json(chatResponse),
  ),
  http.post("/api/sessions/:sessionId/advice", () =>
    HttpResponse.json(adviceResponse),
  ),
  http.post("/api/sessions/:sessionId/approve", () =>
    HttpResponse.json({
      session_id: "S001",
      status: "approved",
      approval_date: "2026-12-05T10:00:00Z",
    }),
  ),
  http.post("/api/sessions/:sessionId/reject", () =>
    HttpResponse.json({
      session_id: "S001",
      status: "rejected",
      approval_date: null,
    }),
  ),
  http.get("/api/sessions", () => HttpResponse.json(sessionListResponse)),
  http.get("/api/sessions/:sessionId", () =>
    HttpResponse.json(sessionDetail),
  ),
  http.get("/api/profile", () => HttpResponse.json(profile)),
  http.get("/api/profile/history", () => HttpResponse.json(historyResponse)),
  http.delete("/api/me", () => HttpResponse.json({ deleted: true })),
];
