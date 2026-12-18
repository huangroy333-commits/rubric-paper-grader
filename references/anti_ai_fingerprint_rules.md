# Reference: Surgical Editing & Natural Academic Prose Guardrails (v2.4)

Use this reference in **Mode B (Pass-2 prose cleanup)** and especially in **Mode C (Post-Humanizer Ultra-Minimal Rescue)** so repairing academic defects does NOT re-inject predictable LLM syntax.

> **Empirical & Honest Scope Note**: External detectors (including Turnitin) use proprietary, periodically updated models and mask low-range scores (`*%` covers 1–19%). No fixed edit percentage guarantees a specific detector output. Internal testing showed that heavy rewriting (~27% word change) AND even ~7.5% edits spread across ~39 paragraphs (cleaning noisy humanizer text and smoothly rephrasing multi-word clauses) can push a `*%` draft back above 30–35%. Therefore: **(1) large structural upgrades belong BEFORE humanizing (Mode B)**; **(2) post-humanizer Mode C must keep newly inserted words ultra-low (~2–5%), touching ONLY fatal factual/citation/terminology/artifact defects while shifting stylistic polish to `comment_only` ("critic seat") for the student to edit in their own voice.**

---

## 1. Two-Stage Editing Discipline & "Critic Seat" Rule

1. **Before Humanizing (Mode B — Full Rubric Upgrade)**:
   - Fix all missing theoretical depth, cross-section contradictions, weak arguments, and word-count issues thoroughly before any humanizer step.
   - Strip LLM clichés, dangling `-ing` summary clauses, and generic filler via the **Any Paper Test** (Section 2).
2. **After Humanizing (Mode C — Ultra-Minimal Defect-Only Rescue + Critic Seat)**:
   - **Target ultra-small newly inserted footprint**: Keep total word-level change low (typically **under 8–10%**, with **newly inserted replacement words ideally ≤3–5%**; pure deletions of tool artifacts/duplicates add zero new AI text).
   - **NEVER rewrite whole paragraphs or polish across dozens of paragraphs**: Preserve ~95% of existing humanised sentence skeletons and irregular cadence intact.
   - **Strict Defect Triage (Replace/Delete vs. Comment-Only)**:
     - **`delete` (zero new AI text)**: Tool debug artifacts (e.g., `(split into two sub-requests)`), duplicated pasted blocks, fabricated numeric brackets (`[16][17]`), stray list numbers.
     - **`replace` (1–8 words max per edit, strictly fatal errors only)**: Fabricated author names/years, inverted logic/polarity/math (`before` vs `after`, `cannot confirm` vs `could ensure`, `matched` vs `mismatched`), inverted core discipline terms (`Shareholder` vs `Stakeholder`), misspelled regulations/acronyms, smashed missing-space typos, blatant exclamation-mark slang.
     - **`comment_only` ("Critic Seat" — student edits manually)**: Mild awkward phrasing, minor wordiness, style preferences, or formatting adjustments. Instruct the student to read those flagged sentences aloud and rewrite phrases they would not naturally say, preserving genuine human cadence.
   - **Avoid paragraph concentration**: Check the script's **Top 3 most-edited paragraphs** output; never let Mode C smoothly rephrase an entire clause or sentence when a 1–3 word surgical swap fixes the error.

---

## 2. LLM Prose Patterns to Avoid Injecting (Adapted from Wikipedia, `blader/humanizer`, & Academic Writing Diagnostics)

During **Pass 2 self-audit**, strip these predictable AI habits from any replacement text:

### A. Overused Cliché Vocabulary
- `delve` / `delve into`
- `pivotal` / `paramount` / `crucial` (as generic intensifiers)
- `underscore` / `underscores` / `showcasing` (use plain `shows`, `indicates`, `reflects`)
- `multifaceted` / `nuanced` / `intricate` / `tapestry` / `realm` / `landscape`
- `foster` / `bolster` / `catalyse` / `harness` / `leverage` (when ordinary domain verbs fit)
- `testament to` / `beacon of` / `paradigm shift` / `double-edged sword`

### B. Formulaic Syntactic & Structural Fingerprints
1. **Negative Parallelisms**: Avoid repeating *"It is not just X; it is Y"*, *"Not only X, but also Y"*, or *"Rather than merely X, it represents Y"*.
2. **Rule-of-Three Adjective / Noun Stacks**: Avoid reflexively grouping three abstract modifiers or parallel clauses (e.g., *"robust, comprehensive, and sustainable"* or *"A does X, B does Y, and C does Z, creating..."*).
3. **Trailing `-ing` Participle Summary Tails**: Avoid tacking on participial wrap-up clauses at the end of sentences (e.g., *"..., highlighting the importance of..."*, *"..., demonstrating strong momentum..."*, *"..., creating distinct risk profiles"*). End cleanly on the concrete claim or split into a plain second sentence.
4. **Em-Dash & Colon Scaffolding Overuse (`—`, `:`)**: Avoid dramatic em dashes or repetitive `"Label: explanation"` scaffolding where ordinary commas or periods belong.
5. **Inflated Significance / Throat-Clearing**: Avoid *"It is worth noting that..."*, *"In today's rapidly evolving..."*, *"plays a vital role in..."*.
6. **Stacked Mechanical Connectors**: Avoid starting adjacent sentences or paragraphs with `Moreover,`, `Furthermore,`, `Additionally,`, `Consequently,`, `Notably,`.
7. **Compulsive Mini-Summaries**: Avoid tacking on formulaic wrap-up sentences that merely repeat a paragraph's opening line.
8. **Any Paper Test (Generic Filler Audit)**: Test every opening, transition, and summary sentence: *"Could this exact sentence be pasted unchanged into an essay on a completely different topic?"* If yes, delete it or anchor it to a specific case, figure, or source in the current paper.

---

## 3. Optional Personal Writing-Style Calibration (Zero-Sample Fallback Included)

- **If the student uploads 1–3 of their own past essays/assignments**: Briefly extract their natural writing profile (typical sentence length range, preferred linking words, active vs. passive ratio, and vocabulary simplicity) and mirror that cadence in Mode B upgrades and Mode C fixes so edits blend seamlessly with the student's real voice.
- **If the student has NO prior writing samples** (common for first-year undergraduates or new Master's students): Do **not** invent an artificial persona; instead apply natural human rhythm directly—mix shorter direct sentences (10–16 words) with medium analytical sentences (18–26 words), use plain discipline verbs, and pass the **Any Paper Test**.
- **Honest verification note**: Style calibration reduces robotic AI phrasing and improves readability, but does **not** guarantee passing any third-party AI detector on its own; students should always verify against their institution's requirements.

---

## 4. Evidence-Safe Surgical Repair Examples

| Humanizer Defect | BAD Fix (Fabricates Authority or Bloats AI Prose) | GOOD Surgical Fix (Minimal Words, Exact Claim Level) |
|---|---|---|
| Informal opener: *"Some folks think remote work kills teamwork."* | *"Existing studies underscore that remote work plays a pivotal, multifaceted role in shaping teamwork."* | Replace `Some folks think` → `One common view is that` (fixes tone without fabricating literature) |
| Humanizer distortion: *"the medicine lowered the heat of the body"* (clinical essay) | Rewrite entire 90-word pharmacology paragraph | Replace `the heat of the body` → `core body temperature` (3 words fixed, exact clinical term restored) |
| Humanizer distortion: *"grieving survey participants skewed the data"* (originally *dissatisfied respondents*) | Rewrite whole methodology paragraph | Replace `grieving survey participants` → `vocal dissatisfied respondents` (precise meaning restored in 3 words) |
| Terminology drift: *"changing fees remain high"* (originally *switching costs*) | Rewrite whole paragraph explaining market lock-in theory | Replace `changing fees` → `switching costs` (2-word surgical fix) |
