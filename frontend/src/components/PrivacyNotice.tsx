export function PrivacyNotice() {
  return (
    <section className="rounded-xl border border-[var(--dm-line)] dm-surface p-6 shadow-sm">
      <div className="mb-5">
        <h2 className="text-xl font-semibold text-[var(--dm-ink)]">
          Privacy Notice
        </h2>

        <p className="mt-1 text-sm text-[var(--dm-ink-2)]">
          Last updated: 9 December 2026
        </p>
      </div>

      <div className="space-y-5 text-sm leading-6 text-[var(--dm-ink-2)]">
        <p>
          Decision Mirror is a research prototype. This notice says what the
          app stores, where it is kept, who can see it, and how to remove it.
          It is written in plain English on purpose. If anything here is
          unclear, ask the project supervisor.
        </p>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">
            What the app stores
          </h3>
          <p>
            When you create an account, we store your email address and your
            password. The password is kept only as a hash (an Argon2 digest),
            never as text anyone can read back. When you sign in, the app gives
            your browser a random sign-in token and stores only a hash of that
            token, with an expiry date one year later. Signing in again creates
            another one.
          </p>
          <p className="mt-2">As you use the app we store:</p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>Your quiz answers: which option you chose for each question.</li>
            <li>
              Each decision you open: the name you give it, what you wrote about
              the situation, the options you listed, the decision text, whether
              it is pending, approved or rejected, and the dates.
            </li>
            <li>
              Your conversation about each decision: your messages and the
              assistant&apos;s replies.
            </li>
            <li>
              What the model extracted from an approved decision: the trait
              scores, a confidence value, the quotes it used as evidence, any
              situational factor it noticed, and whether the output passed
              validation.
            </li>
            <li>
              A numeric vector of each approved decision text, plus a SHA-256
              hash of that text. The app uses these vectors to find your own
              similar past decisions. The model that produces them runs on our
              server.
            </li>
          </ul>
          <p className="mt-2">
            All of this lives in one SQLite database file on the project&apos;s
            server. The app does not encrypt that file itself; access is
            controlled by the server and by your login.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">
            What leaves the server, and to whom
          </h3>
          <p>
            Some features ask a language model for help. The model is not ours.
            The text goes to <strong>Cloudflare</strong> (Cloudflare Workers AI,
            cloudflare.com) or, if Cloudflare cannot answer, to{' '}
            <strong>Groq</strong> (groq.com). Both serve the same model,{' '}
            <code>gpt-oss-120b</code>, through their API, and the app sends
            each request to one of them. Whichever provider answers receives:
          </p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>
              When the assistant asks you a question, or turns your
              conversation into one decision text: what you wrote about the
              situation, the options you listed, and the conversation so far.
            </li>
            <li>
              When you approve a decision: the decision text, so the model can
              pull out trait scores and the quotes that support them. That
              request also carries an internal id for the decision and the
              language, but not your email address.
            </li>
          </ul>
          <p className="mt-2">
            Your email address and your password are never sent to either
            provider.
          </p>
          <p className="mt-2">
            Groq&apos;s published API terms say it does not use what you send to
            train or fine-tune models, and does not keep it except as needed to
            run the service, follow the law, keep the service reliable, or check
            compliance with its acceptable-use policy. That is Groq&apos;s
            statement about Groq&apos;s own systems, not something this app can
            enforce. The source is section 4.2 of the Groq Services Agreement,
            last modified 22 June 2026. Cloudflare&apos;s Workers AI terms apply
            when Cloudflare answers; Cloudflare states that it does not use
            Workers AI inputs or outputs to train its models. Neither statement
            is something this app can enforce.
          </p>
          <p className="mt-2">
            Nothing else leaves the server. There is no analytics, no
            advertising and no other third party. (The app downloads the
            embedding model&apos;s weights from Hugging Face the first time it
            runs. That is a download, not your text going out.)
          </p>
          <p className="mt-2">
            One part of the app is not switched on yet. When the advice step is
            turned on, it will send your trait scores, the situation, the
            options and short text of up to three of your own earlier approved
            decisions to the same providers. We will update this notice and its
            date before that happens.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">
            Who can see your data
          </h3>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>
              <strong>You.</strong> Every request to the app is checked against
              your login, and one account cannot read another account&apos;s
              data.
            </li>
            <li>
              <strong>The project team.</strong> This is a student research
              prototype, not a locked product. Team members who run the server
              or hold the database file can read what is in it. We use it only
              to build and check the project.
            </li>
            <li>
              <strong>Reviewers.</strong> When we evaluate how well the
              assistant works, two reviewers read samples of the questions it
              asks and the summaries it writes. If a sample comes from your
              account, they see the text in it.
            </li>
            <li>
              <strong>Cloudflare</strong> and <strong>Groq</strong>, for the
              text listed above, when a feature calls the model.
            </li>
            <li>
              <strong>Nobody else.</strong> We do not sell your data or share it
              with advertisers.
            </li>
          </ul>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">
            How long we keep it
          </h3>
          <p>
            Your data stays while your account exists. The app has no automatic
            expiry and keeps no separate archive of it.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">
            Deleting your account
          </h3>
          <p>
            Deleting your account from the app removes, in a single
            transaction: your account record (email and password hash); your
            sign-in sessions, so an old token stops working; your decisions;
            your conversations; your quiz answers; the extraction results; the
            trait scores derived from them; and the decision vectors. You get
            confirmation only after that finishes.
          </p>
          <p className="mt-2">
            Two things deletion cannot undo. Text already sent to Cloudflare or
            Groq is handled under that provider&apos;s terms, and anything you
            have copied out of the app is outside our control. If you cannot
            use the control, contact the project supervisor and ask for
            deletion.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">
            When the research project ends
          </h3>
          <p>
            The team deletes the study database at the end of the project.
            Write-ups report counts and summaries from the evaluation, not your
            individual stories.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">
            Please do not enter
          </h3>
          <p>
            Passwords, card or payment details, government identifiers, medical
            details, or information about another person. The app is not built
            to protect that kind of information.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">Mistakes</h3>
          <p>
            This is a research prototype. It can be wrong about you, and its
            output is not professional, medical, legal or financial advice. Do
            not rely on it for a decision you cannot undo.
          </p>
        </div>

        <div>
          <h3 className="mb-1 font-semibold text-[var(--dm-ink)]">Changes</h3>
          <p>
            If what the app does changes, this notice changes with it and the
            date at the top changes too.
          </p>
        </div>
      </div>
    </section>
  );
}
