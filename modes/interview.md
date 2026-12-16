# Mode: Interview Prep

Use this when the user has an OA, phone screen, or interview scheduled.

## Inputs

- The job record (`get_job` via the `job-ops` MCP, or `jobboard brief <key>`), including the cached JD.
- The resume actually submitted (`resume_pdf_path`, or `output/completed-resumes/`).
- `profile/master.md` and the fit report in `reports/` if one exists.

## Output

Write `reports/<date>-<company>-interview-prep.md` with:

1. **Format**: what this stage usually is at this company (OA platform, live coding, system design, behavioral),
   from the email and public sources. Say when it is a guess.
2. **Their stack and problems**: what the team builds, from the JD and the company's engineering blog.
3. **Resume defense**: for each bullet on the submitted resume, the one question most likely asked and a
   two-sentence answer grounded in `master.md`. Flag any bullet the user cannot back with specifics.
4. **Story bank**: five STAR stories from `master.md`, each mapped to the behavioral questions it answers.
   Keep them in `reports/story-bank.md` and reuse them across companies.
5. **Technical drill**: ten practice problems matched to the stage (e.g. arrays/graphs for an OA, an API or
   queue design for a system design round), easiest first.
6. **Questions to ask**: four specific to this team.

After the interview, ask how it went and record a debrief at the bottom: questions asked, weak spots,
next-round prediction. Update the status with `set_status` only after the user confirms.
