import { http, HttpResponse } from "msw";
import type { components } from "../api/schema";
import quizContent from "../data/quiz_content_v1.json";

// ==========================================
// AUTH
// ==========================================

const authResponse = {
  user_id: "U001",
  access_token: "mock-access-token",
  token_type: "bearer",
} satisfies components["schemas"]["AuthResponse"];

// ==========================================
// TYPES
// ==========================================

type ChatMessage = {
  role: "user" | "system";
  text: string;
  created_at: string;
};

type MockSession = {
  session_id: string;
  decision_id: string;
  name: string | null;
  context_paragraph: string | null;
  decision_text: string;
  options: string[];
  decision_date: string;
  status: "pending" | "approved" | "rejected";
  reminder_due: boolean;
  approval_date: string | null;
  saved_chat: ChatMessage[];
};

// ==========================================
// LOCAL STORAGE
// ==========================================

const STORAGE_KEY = "decision_mirror_sessions";
const COUNTER_KEY = "decision_mirror_next_session";

const initialSession: MockSession = {
  session_id: "S001",
  decision_id: "D001",
  name: "Career decision",
  context_paragraph:
    "Considering a new opportunity while finishing university.",
  decision_text: "Should I accept the role?",
  options: ["Accept the role", "Decline the role"],
  decision_date: "2026-12-01T10:00:00Z",
  status: "pending",
  reminder_due: false,
  approval_date: null,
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
};

function loadSessions(): MockSession[] {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);

    if (saved) {
      return JSON.parse(saved) as MockSession[];
    }
  } catch (error) {
    console.error("Could not load saved sessions:", error);
  }

  return [initialSession];
}

function saveSessions(sessions: MockSession[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
  } catch (error) {
    console.error("Could not save sessions:", error);
  }
}

function getNextSessionNumber(): number {
  const stored = Number(localStorage.getItem(COUNTER_KEY));

  if (Number.isFinite(stored) && stored >= 2) {
    return stored;
  }

  return 2;
}

function saveNextSessionNumber(number: number) {
  localStorage.setItem(COUNTER_KEY, String(number));
}

function getSession(sessionId: string): MockSession | undefined {
  return loadSessions().find(
    (session) => session.session_id === sessionId,
  );
}

function updateSession(updatedSession: MockSession) {
  const sessions = loadSessions();

  const index = sessions.findIndex(
    (session) => session.session_id === updatedSession.session_id,
  );

  if (index === -1) {
    sessions.push(updatedSession);
  } else {
    sessions[index] = updatedSession;
  }

  saveSessions(sessions);
}

// Initialize storage without overwriting existing data.
if (!localStorage.getItem(STORAGE_KEY)) {
  saveSessions([initialSession]);
}

// ==========================================
// PROFILE
// ==========================================

const profile = {
  traits: [
    {
      trait_id: "T01",
      score: 0.68,
      confidence: 0.7,
      status: "sufficient",
      n_observations_used: 3,
    },
    {
      trait_id: "T02",
      score: 0.54,
      confidence: 0.6,
      status: "sufficient",
      n_observations_used: 2,
    },
    {
      trait_id: "T03",
      score: 0.61,
      confidence: 0.5,
      status: "sufficient",
      n_observations_used: 2,
    },
    {
      trait_id: "T04",
      score: 0.73,
      confidence: 0.7,
      status: "sufficient",
      n_observations_used: 4,
    },
    {
      trait_id: "T05",
      score: 0.49,
      confidence: null,
      status: "insufficient",
      n_observations_used: 1,
    },
    {
      trait_id: "T06",
      score: 0.82,
      confidence: 0.6,
      tier: "moderate",
      usable_count: 5,
      shift_flag: false,
    },
  ],
  description:
    "A developing profile shaped by a small number of recorded decisions.",
} satisfies components["schemas"]["ProfileResponse"];

// ==========================================
// QUIZ
// ==========================================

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

// ==========================================
// ADVICE
// ==========================================

const adviceResponse = {
  pattern: "You are prioritizing growth and learning.",
  tension:
    "The opportunity competes with your current commitments.",
  options: ["Accept the role", "Decline the role"],
  ranked_options: [
    {
      option: "Accept the role",
      rank: 1,
      justification:
        "This best matches the stated priority of learning.",
    },
    {
      option: "Decline the role",
      rank: 2,
      justification:
        "This preserves more time for current commitments.",
    },
  ],
} satisfies components["schemas"]["AdviceResponse"];

const assistantReply =
  "How does the timing affect your decision?";

// ==========================================
// HISTORY
// ==========================================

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
    {
      decision_id: "D004",
      observed_at: "2026-12-01T10:00:00Z",
      trait_id: "T06",
      score: 0.82,
      confidence: 0.6,
    },
  ],
} satisfies components["schemas"]["HistoryResponse"];

// ==========================================
// SESSION SUMMARY
// ==========================================

function getSessionSummary(session: MockSession) {
  return {
    session_id: session.session_id,
    decision_id: session.decision_id,
    name: session.name,
    context_paragraph: session.context_paragraph,
    decision_text: session.decision_text,
    options: session.options,
    decision_date: session.decision_date,
    status: session.status,
    reminder_due: session.reminder_due,
  };
}

// ==========================================
// HANDLERS
// ==========================================

export const handlers = [
  // AUTH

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

  http.post("/api/auth/login", () =>
    HttpResponse.json(authResponse),
  ),

  // QUIZ

  http.get("/api/quiz", () =>
    HttpResponse.json(quizResponse),
  ),

  http.post("/api/quiz/answers", () =>
    HttpResponse.json(quizSubmissionResponse),
  ),

  // CREATE SESSION

  http.post("/api/sessions", async ({ request }) => {
    const body = (await request.json()) as {
      name?: string;
      context_paragraph?: string;
      decision_text?: string;
      options?: string[];
    };

    const number = getNextSessionNumber();

    const sessionId = `S${String(number).padStart(3, "0")}`;
    const decisionId = `D${String(number).padStart(3, "0")}`;

    saveNextSessionNumber(number + 1);

    const now = new Date().toISOString();

    const newSession: MockSession = {
      session_id: sessionId,
      decision_id: decisionId,
      name: body.name ?? "New Decision",
      context_paragraph: body.context_paragraph ?? "",
      decision_text:
        body.decision_text ??
        body.context_paragraph ??
        body.name ??
        "New decision",
      options: body.options ?? [],
      decision_date: now,
      status: "pending",
      reminder_due: false,
      approval_date: null,
      saved_chat: [
        {
          role: "system",
          text:
            "Welcome! I'm here to help you explore your decision. Let's take a closer look at your thoughts, feelings, and the factors influencing your choices.",
          created_at: now,
        },
      ],
    };

    updateSession(newSession);

    return HttpResponse.json(newSession, { status: 201 });
  }),

  // GET ALL SESSIONS

  http.get("/api/sessions", () => {
    const sessions = loadSessions();

    return HttpResponse.json({
      sessions: sessions.map(getSessionSummary),
    });
  }),

  // GET ONE SESSION

  http.get("/api/sessions/:sessionId", ({ params }) => {
    const sessionId = String(params.sessionId);
    const session = getSession(sessionId);

    if (!session) {
      return HttpResponse.json(
        { detail: "Session not found" },
        { status: 404 },
      );
    }

    return HttpResponse.json(session);
  }),

  // SEND MESSAGE

  http.post(
    "/api/sessions/:sessionId/messages",
    async ({ params, request }) => {
      const sessionId = String(params.sessionId);
      const session = getSession(sessionId);

      if (!session) {
        return HttpResponse.json(
          { detail: "Session not found" },
          { status: 404 },
        );
      }

      if (session.status !== "pending") {
        return HttpResponse.json(
          { detail: "This session is already closed." },
          { status: 409 },
        );
      }

      const body = (await request.json()) as {
        message?: string;
      };

      const messageText = body.message?.trim();

      if (!messageText) {
        return HttpResponse.json(
          { detail: "Message is required." },
          { status: 422 },
        );
      }

      const now = new Date().toISOString();

      const userMessage: ChatMessage = {
        role: "user",
        text: messageText,
        created_at: now,
      };

      const assistantMessage: ChatMessage = {
        role: "system",
        text: assistantReply,
        created_at: new Date(Date.now() + 1000).toISOString(),
      };

      session.saved_chat.push(userMessage, assistantMessage);

      updateSession(session);

      return HttpResponse.json({
        user_message: userMessage,
        assistant_message: assistantMessage,
        ready_to_consolidate: false,
      });
    },
  ),

  // GET ADVICE

  http.post("/api/sessions/:sessionId/advice", ({ params }) => {
    const sessionId = String(params.sessionId);
    const session = getSession(sessionId);

    if (!session) {
      return HttpResponse.json(
        { detail: "Session not found" },
        { status: 404 },
      );
    }

    if (session.status !== "pending") {
      return HttpResponse.json(
        { detail: "This session is already closed." },
        { status: 409 },
      );
    }

    return HttpResponse.json({
      ...adviceResponse,
      options: session.options,
    });
  }),

  // APPROVE

  http.post("/api/sessions/:sessionId/approve", ({ params }) => {
    const sessionId = String(params.sessionId);
    const session = getSession(sessionId);

    if (!session) {
      return HttpResponse.json(
        { detail: "Session not found" },
        { status: 404 },
      );
    }

    if (session.status !== "pending") {
      return HttpResponse.json(
        { detail: "This session is already closed." },
        { status: 409 },
      );
    }

    const approvalDate = new Date().toISOString();

    session.status = "approved";
    session.approval_date = approvalDate;

    updateSession(session);

    return HttpResponse.json({
      session_id: session.session_id,
      status: session.status,
      approval_date: approvalDate,
    });
  }),

  // REJECT

  http.post("/api/sessions/:sessionId/reject", ({ params }) => {
    const sessionId = String(params.sessionId);
    const session = getSession(sessionId);

    if (!session) {
      return HttpResponse.json(
        { detail: "Session not found" },
        { status: 404 },
      );
    }

    if (session.status !== "pending") {
      return HttpResponse.json(
        { detail: "This session is already closed." },
        { status: 409 },
      );
    }

    session.status = "rejected";
    session.approval_date = null;

    updateSession(session);

    return HttpResponse.json({
      session_id: session.session_id,
      status: session.status,
      approval_date: null,
    });
  }),

  // PROFILE

  http.get("/api/profile", () =>
    HttpResponse.json(profile),
  ),

  http.get("/api/profile/history", () =>
    HttpResponse.json(historyResponse),
  ),

  // DELETE ACCOUNT

  http.delete("/api/me", () =>
    HttpResponse.json({ deleted: true }),
  ),
];