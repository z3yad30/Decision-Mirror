import type { components } from "../api/schema";
import { Button } from "./ui/button";

export type SessionSummary = components["schemas"]["SessionSummary"];

const SEVEN_DAYS_MS = 7 * 24 * 60 * 60 * 1000;

export function getPendingAgeDays(decisionDate: string): number {
  const parsed = Date.parse(decisionDate);
  if (Number.isNaN(parsed)) return 0;
  return Math.floor((Date.now() - parsed) / (24 * 60 * 60 * 1000));
}

export function isReminderDue(
  session: Pick<SessionSummary, "status" | "decision_date" | "reminder_due">,
): boolean {
  if (session.status !== "pending") return false;
  if (session.reminder_due) return true;
  const parsed = Date.parse(session.decision_date);
  if (Number.isNaN(parsed)) return false;
  return Date.now() - parsed > SEVEN_DAYS_MS;
}

interface ReminderCardProps {
  sessions: SessionSummary[];
  onSelectSession: (sessionId: string) => void;
}

export function ReminderCard({ sessions, onSelectSession }: ReminderCardProps) {
  const overdueSessions = sessions.filter(isReminderDue);

  if (overdueSessions.length === 0) {
    return null;
  }

  return (
    <div
      role="alert"
      className="mb-6 rounded-lg border border-amber-300 dark:border-amber-400/40 bg-amber-50 dark:bg-amber-500/15 p-4 text-amber-950 dark:text-amber-100 shadow-sm"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-amber-900 dark:text-amber-100">
            Pending Decision Reminder ({overdueSessions.length})
          </h2>
          <p className="mt-1 text-sm text-amber-800 dark:text-amber-200">
            {overdueSessions.length === 1
              ? `"${overdueSessions[0].name || "Untitled decision"}" has been pending for over 7 days (${getPendingAgeDays(overdueSessions[0].decision_date)} days). Review and approve it to update your profile.`
              : `You have ${overdueSessions.length} decisions pending for more than 7 days. Review and approve them to keep your profile up to date.`}
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {overdueSessions.map((session) => (
            <Button
              key={session.session_id}
              type="button"
              size="sm"
              variant="outline"
              className="border-amber-400 dm-surface text-amber-900 dark:text-amber-100 hover:bg-amber-100 dark:hover:bg-amber-500/25 dark:bg-amber-500/20"
              onClick={() => onSelectSession(session.session_id)}
            >
              Review: {session.name || session.session_id}
            </Button>
          ))}
        </div>
      </div>
    </div>
  );
}

export default ReminderCard;