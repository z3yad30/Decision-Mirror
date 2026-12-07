export function PrivacyNotice() {
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
      <div className="mb-5">
        <h2 className="text-xl font-semibold text-gray-900">
          Privacy Notice
        </h2>

        <p className="mt-1 text-sm text-amber-700">
          Draft - For Supervisor Review
        </p>
      </div>

      <div className="space-y-5 text-sm leading-6 text-gray-600">
        <div>
          <h3 className="mb-1 font-semibold text-gray-900">
            What this app collects
          </h3>
          <p>
            Decision Mirror collects the information you choose to enter:
            your quiz answers, the text of decisions you record, chats you
            have with the app, and scores derived from those answers and
            decisions. It also stores information needed to keep these
            items connected to your account.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-gray-900">
            How decision text is used
          </h3>
          <p>
            When an extraction feature is used, the text of an approved
            decision is sent to an external LLM provider to extract
            decision traits. The app asks the provider for trait scores
            and evidence; it does not send quiz gold answers or unrelated
            account fields as part of that extraction.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-gray-900">
            Who can see your data
          </h3>
          <p>
            Your quiz answers, decision text, chats, and derived scores
            are visible only to you in this prototype. Project staff must
            not use them for other purposes outside review or testing.
            The provider processes decision text as needed to provide
            extraction, according to the provider terms in effect.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-gray-900">
            How long data is kept
          </h3>
          <p>
            Your data is kept while your account is active. The project
            does not define a separate automatic deletion period in the
            approved Chapter 1 and Chapter 3 drafts; if a fixed period is
            later required, this notice must be updated before it is used.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-gray-900">
            How to delete everything
          </h3>
          <p>
            Use the account deletion control when it is available.
            Deleting your account removes your profile, decision history,
            chats, quiz responses, extracted traits, observations, and
            associated application records. You should receive
            confirmation only after this deletion finishes. If you need
            deletion help before the control is available, contact the
            project supervisor.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-gray-900">
            About research use
          </h3>
          <p>
            Do not enter passwords, payment details, government
            identifiers, or information about another person. The system
            is a research prototype and can make mistakes; it is not a
            clinical or professional advice service.
          </p>
        </div>
      </div>
    </section>
  );
}