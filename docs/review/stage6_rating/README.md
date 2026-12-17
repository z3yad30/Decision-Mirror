# Stage 6 human rating sheets

Empty on purpose. These sheets are for a person to fill by hand while reading a real
session; nothing here is generated, scored or filled by the code.

`template.csv` holds the header only. Copy it to `session-<session_id>.csv` when a real
session is ready to rate, so every row belongs to the session named in the file.

One row is one session. The columns are:

- **option-coverage**: every option the person listed was asked about.
- **one-question**: each question asked one thing, not two joined together.
- **builds-on-answer**: each question took up what the person had just said.
- **contains a connection the person did not state**: the reading connects something
  they said without connecting it themselves, rather than retelling it.
- **justification names a real strain**: each ranked option's justification names what
  the option costs, not only what it fits.

They are empty because the plan changed: no real-model run and no live session was
allowed while the API keys were used up, so there was nothing to rate. Recorded as
"not run" in `docs/review/PR54_closeout.md`.
