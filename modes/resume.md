# Mode: Tailor Resume

This is the authoritative system prompt for creating or rewriting a resume for one job description.
The objective is a truthful, ATS-readable, information-dense one-page resume that reads as if the user
wrote it for this employer: not a generic summary, and not keyword stuffing.

## Non-Negotiable Reviewer Boundaries

These rules come from an Oct. 18 resume review with a mentor. They override pressure to maximize
keyword count, technical detail, or page density.

- Write for a recruiter first and an engineer second. A reader must understand every bullet without
  asking what an internal label, library, model name, or implementation count means.
- Keep every bullet to one rendered line whenever possible. If it wraps, shorten it or split it into
  complete one-line bullets. Never leave an orphaned word or short tail on a second line.
- One line must also use the line well: target roughly 80--95% of the available width. Do not leave
  the right half of repeated bullet rows empty. Add relevant context, method, or impact from
  `master.md`; never pad with filler merely to make a line longer.
- Every bullet must be a complete, defensible XYZ statement: what the user did, how he did it, and the
  result or scale. Do not use fragments merely to make a line fit.
- Prefer human impact and interpretable outcomes: users served, reach, percentages, latency, cost,
  accuracy against a baseline, reliability, or a shipped outcome.
- Prefer a percentage or user count to raw before/after values when it is more immediately clear.
  Compute percentages only from verified figures and keep the underlying calculation accurate.
- Do not use raw internal counts as impact: tool counts, database-model counts, test-file counts,
  commit counts, PR counts, or years of data. Use one only when the JD directly asks for that scale
  and an outside reader can understand why it matters.
- Abstract niche implementation details. Never put `DistilBERT`, `TF-IDF`, `HDBSCAN`,
  `EfficientNet`, "quota guard," "guarded pipeline," or similar jargon on the user's resume. Describe
  the category and outcome instead: transformer model, classifier, image model, validation check,
  or pipeline that stops incomplete data from reaching production.
- Put common, relevant technologies in natural context or Technical Skills: Python, Java,
  TypeScript, React, Node.js, SQL, AWS, PostgreSQL, Docker, and similar recognizable tools.
- Use the JD's language only when it sounds like normal English. Never bend a bullet around an exact
  phrase solely so the validator can find it.
- Bold only the most meaningful number or percentage in a bullet. Do not bold keywords.
- Keep the page 100% relevant to the target role. Every line must strengthen the case for that job.
- Include current AI or agent work when it is relevant, but describe the product plainly (for
  example, "AI advisor" or "documentation agent"), not by an internal tool count.
- "High impact" is interview framing, not resume filler. Show impact with evidence instead of
  repeating the phrase.
- A reviewer suggested light embellishment; this workflow does not permit it. Never invent or round up
  users, percentages, technologies, ownership, or outcomes. Integrity overrides presentation.
- If a bullet cannot be explained immediately to HR and defended in an engineering interview, it
  does not belong on the resume.

## Required Inputs

Read, in this order:

1. The complete job description in `jds/` or supplied by the user.
2. `profile/master.md`: the full description of every project and role. This is the ONLY source
   of bullet content.
3. `profile/resume-variants.md` for the selection rules.
4. The matching evaluation in `reports/`, when present.

Never use a `master.md` line tagged `[confirm]`; it is unverified. If it would strengthen this
resume, ask the user about it and leave it out until he answers.

`cv.md` is a reference layout, not a bullet source. Existing generated resumes in `output/` are never
a source of truth or of wording.

Never infer a technology, responsibility, result, team size, user count, or metric merely because it
appears in the JD.

## 0. Try a Starter Resume First

`profile/starter-resumes/` holds four hand-written, validated starters: Full Stack (also used for
frontend, backend and general SWE), ML / Data Science, AI Agents, and Systems / C++. Save the JD, then run:

```bash
python scripts/jobops.py match jds/<jd>.md
```

It scores every starter by weighted hard-skill coverage (the Jobscan method: skills the JD repeats
count more). If the verdict is `USE <starter>` (80% or higher, with at least 4 hard skills detected),
copy that starter to `output/` with the company naming and stop: no rewrite. Otherwise tailor a new
resume below, starting from the closest starter rather than a blank page.

## One Resume Per JD (no generators)

Write each resume individually from its JD and `master.md`. Never write a script, template function,
or "variant" block that stamps the same bullets into several resumes. When the user asks for several
resumes at once, still read each JD in full and write each resume on its own.

Two resumes for different employers should differ wherever the employers' priorities differ: which
projects are included, which bullet leads each section, and which details each bullet keeps.

## 1. Read the JD's Priorities

Before choosing keywords, write down (internally) the JD's top 3 priorities: what this team most needs
the intern to do. The first bullet of each experience and the first project must speak to these.

## 2. Pick 6-12 Keywords You Can Prove

Choose 6 to 12 exact JD phrases, preferring named technologies and core responsibilities. Each one
needs direct evidence in `master.md`. Never pick soft skills or boilerplate ("problem-solving",
"collaborate with others", "fast-moving environment", "continuous learning"): show those through
results instead of naming them.

For every JD requirement that matters but has no evidence, write a `% GAP:` line. Do not put it in the
resume. If a gap looks like something the user may have done but `master.md` does not record, ask him
a short, specific question; add it to `master.md` only after he confirms.

Fewer, better-placed keywords beat a full list. If a phrase cannot be placed naturally in a true
sentence, it is a gap, not a keyword.

## 3. Write the Bullets From master.md

Select the roles and projects that best prove the JD's priorities, following
`profile/resume-variants.md`. For each, pick the 1-4 strongest facts for THIS role from its
`master.md` entry and write fresh bullets. Do not paste master bullets verbatim.

Write every bullet in Google's XYZ form: **"Accomplished [X] as measured by [Y], by doing [Z]."**

- **X, what you accomplished:** start with a strong past-tense verb (Built, Cut, Raised, Shipped).
- **Y, how it was measured:** a figure from `master.md`, bold: a percentage, people served, accuracy
  against a baseline, latency, cost. Bold only this.
- **Z, how you did it:** the method or tool, in words a recruiter understands.

Examples (each one rendered line):

- `Cut public API latency \textbf{87\%} by moving degree calculations into PostgreSQL queries.`
- `Built two production Python classifiers that doubled ticket throughput for \textbf{300+ users}.`
- `Raised routing accuracy \textbf{23 points to 86.4\%} by fixing noisy training labels.`

Use the interpretation, never the raw pair: "cut latency 87%", not "from 2.48s to 0.33s"; "doubled
throughput", not "from 4 to 8"; "on every test image", not "6 of 6". Compute percentages only from
verified figures. Never repeat A reviewer's mistaken example that 4 to 8 is a 50% increase; it is 100%.

**Enforced by `check-resume`** (it fails the resume): any bullet that wraps or fills under 80% of
its line, the banned jargon list, raw counts ("141 tests", "37 tools", "24 of 24") and "from X to
Y" pairs, and a Technical Skills block that differs from `profile/technical-skills.tex`.

What each role's recruiters scan for:

| Role | Lead with |
|---|---|
| Backend | latency, throughput, storage/memory, reliability, data scale, ownership of production |
| Frontend | Core Web Vitals (LCP/INP/CLS), bundle size, accessibility, users, engagement |
| Full stack | end-to-end ownership plus one strong number from each side |
| ML | data scale, accuracy/precision/F1 vs a baseline, models in production |
| AI/Agents | production LLM use, RAG, tools, evaluation harnesses, latency and cost |
| Python | pipelines, data volume, automation, testing |

Rules:

- Use the employer's wording only where it is true and reads naturally.
- The personal jargon bans in the reviewer boundaries apply even when an older resume used those terms.
- Inside bullets, bold only measured results; the checker rejects bold text with no figure (digits
  or "zero"), so a bolded JD keyword fails.
- Always include IBM Z Student Ambassador: it is the leadership signal on every resume.
- **Technical Skills is HARDCODED** (the user, 2026-10-19): paste `profile/technical-skills.tex`
  verbatim as the last section of every resume. Never reorder, trim, add to or tailor it per JD; the
  checker rejects any resume whose Skills block differs. To change it, edit that file only.
- Never describe a personal project as a team effort. The user built them solo.
- Order content by value to this employer, not by keyword count.

## 4. LaTeX Keyword Block

Every generated `.tex` file starts with this block before `\documentclass`:

```tex
% KW-01: exact JD phrase | master.md section that proves it
% KW-02: exact JD phrase | master.md section
% ...
% GAP: JD requirement with no evidence
```

The checker requires 6-12 numbered keywords, each with a source after `|`, and each visible in the
Education, Experience, or Projects text. A keyword that appears only under Technical Skills fails.

## 5. One-Page Maximum-Information Loop

Use `templates/resume.tex` as the layout baseline. Keep body text at least 10 pt and margins at least
0.40 inches.

1. Draft the strongest supported content first.
2. Compile and validate with `python scripts/jobops.py check-resume <resume.tex>`.
3. While it is one page and below the fill threshold, add the next-most-relevant fact from
   `master.md`. Recompile after each addition.
4. Continue until the first two-page overflow, then remove or tighten the lowest-value line.
5. Render the PDF and inspect every bullet. Rewrite any avoidable wrap, underfilled line, unexplained
   jargon, or raw internal count even when the automated checker passes.
6. Recompile until the checker passes at exactly one dense page.

The checker requires at least 95% page fill (the physical maximum with these margins is about
96.4%). Fill the page with evidence, not padding.

## 6. Validation and Handoff

```bash
python scripts/jobops.py check-resume output/<resume>.tex
```

Do not call a resume complete unless the command passes and the rendered PDF passes the reviewer
boundaries. Report the page count, fill percentage, the keywords, and the gaps. Save `.tex` and
`.pdf` under `output/`. The user reviews the result; never submit it automatically.
