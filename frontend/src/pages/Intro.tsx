import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api } from "../api/client";
import { Button } from "../components/ui/button";
import { clearSession } from "../lib/journey";

/**
 * The screen between the account and the reflection. It says what the next step
 * is before the first question, and lets the person start now or come back
 * later instead of dropping them into the quiz with no explanation.
 */
export function Intro() {
  const navigate = useNavigate();
  const [questionCount, setQuestionCount] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function loadCount() {
      const { data } = await api.GET("/quiz", {});
      if (!cancelled && data?.questions?.length) {
        setQuestionCount(data.questions.length);
      }
    }

    void loadCount();

    return () => {
      cancelled = true;
    };
  }, []);

  const count = questionCount ?? 25;

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-3xl items-center">
      <section className="dm-card dm-rise w-full rounded-[30px] p-6 md:p-10">
        <p className="dm-eyebrow">Before you start</p>

        <h1 className="dm-display dm-display-xl mt-3 text-[var(--dm-ink)]">
          A {count}-question reflection.
        </h1>

        <p className="mt-5 text-sm leading-7 text-[var(--dm-ink-2)]">
          The next step is a reflection of {count} questions about how you
          decide. You answer by choosing between statements, and it takes a few
          minutes.
        </p>

        <p className="mt-3 text-sm leading-7 text-[var(--dm-ink-2)]">
          Your answers build your profile: the patterns behind your choices,
          shown back to you with the answers they came from. Nothing here is a
          test and there are no right answers.
        </p>

        <div className="mt-8 flex flex-wrap items-center gap-3">
          <Button
            className="dm-button border-0"
            onClick={() => navigate("/quiz")}
            type="button"
          >
            Start the reflection
          </Button>

          <Button
            onClick={() => {
              // Coming back later keeps the account: signing out only ends this
              // visit, and the next sign-in lands on the reflection again.
              clearSession();
              navigate("/login", { replace: true });
            }}
            type="button"
            variant="outline"
          >
            Do it later
          </Button>
        </div>

        <p className="mt-6 text-xs leading-6 text-[var(--dm-ink-2)]">
          Choosing "Do it later" signs you out. Sign in again and the reflection
          is still waiting.
        </p>
      </section>
    </div>
  );
}

export default Intro;
