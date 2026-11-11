# What "helpful" means: the student outcomes

The test for every screen and every reply: a stressed 9th grader, five minutes, a phone. If a feature does not help that student, cut it. These five outcomes are phase 3 of the harness (`harness/phases/phase-3-student-outcomes.json`). The seed cases that define "good" are in `backend/tests/evals/outcomes.json`.

## 1. Know exactly what to do next (the top priority)

**The moment:** the student opens the app and does not know what matters.
**What they see:** one card with a verb-first title, why now, up to three short how-to lines, a time estimate, a done-when sentence, and a due date only when a source backs it. Buttons: Done, Not now. At most two alternatives sit behind "other things".
**Rules**
- Exactly one primary step; small (30 minutes or less, ideally 15).
- A date is shown only when it has a source, url and as-of date. Never from memory.
- A step the student dismissed does not come straight back.
- Chat and Home never disagree. A counselor reply ends with the next step, or with one question when it needs an answer first, never with neither.

**Today:** `home_service._next_step` is a fixed ladder (onboarding, transcript, resume, quiz, plan, next task, save plan, review facts, then a generic "Discover something new"). It ignores deadlines, grade, urgency and effort, and it cannot tell a 15-minute step from a 3-hour one.
**Pass 1 builds:** `next_step_service.py` (candidates, scoring, one primary), the API, the events table, `deadlines.json`, and the Home card and counselor using it.

## 2. Find careers that fit

**What they see:** for each match, 2 to 3 reasons that say where they came from ("from your quiz", "you told us", "your Anatomy class"), one honest "check this" note, and a shortlist with one concrete next action (a day-in-the-life video, a person to ask, a related class).
**Rules:** every reason points to something the student actually gave; no "you'll love it" or "perfect for you"; when there is little to go on, say so and suggest the quiz.
**Today:** `/careers/for-me` ranks matches but gives no reasons.

## 3. Plan college and costs

**What they see:** an estimated yearly cost range with its source and as-of date, scholarships worded "may qualify" (never a promise), a side-by-side of up to three colleges, what would change the estimate (for example more service hours), and sourced deadlines.
**Rules:** figures come from the data files only; missing data says "I don't have that"; an estimate is always a range.
**Today:** `college_match.py` ranks majors and minors; `florida_colleges.json` and `college_scholarships.json` exist; there is no cost view.

## 4. Get unstuck

**What they see:** one short sentence that acknowledges the feeling, one small step (10 minutes or less), at most three choices, at most one question, and a "pick for me" default. Jargon is explained where it appears ("FAFSA is..."), from a sourced glossary.
**Rules:** the crisis path always wins and is untouched; plain words a 9th grader uses; never a list of ten things.
**Today:** eight "undecided" eval cases exist; there is no stuck detector and no glossary.

## 5. See the whole path (the roadmap)

**What they see:** a path for a career they care about, in six stretches (next 2 weeks, this semester, this school year, rest of high school, after high school, 5+ years out), with a clear "you are here". Every step has the same shape as a Next Step (why, how, done-when, time). Costs and scholarships line up with the college estimates. If something in the path changed since they made it, they are told what, and one tap refreshes it without un-checking what they already did.
**Rules:** a resource can only be one from the curated list, never invented; a date appears only with a source; nothing a researcher or checker finds reaches students until the person approves it; a refresh never loses progress.
**Today:** the roadmap is written once by the model and then frozen. The curated list (`career_resources.json`) has 93 links and no dates, so nothing says when something went stale, and there is no "what changed" for the student.
**Pass 1 builds:** "you are here", the shared step shape, `url` / `as_of` / `last_checked` on every resource, a link and content checker, an update review queue, and the "updated since you made this" refresh.

### Real-time updates, safely

Facts change: deadlines move, programs end, scholarships open. The free web-search server (DuckDuckGo, no API key) is given to a **research agent**, not to the student chat. It checks your data against current official pages, drafts proposals with a source and a date, and you approve what goes in. Students then see vetted, dated facts, flagged when something changed. Live search inside the student chat is deliberately not in the first release: results can be wrong or stale, pages can carry hidden instructions, and a student's question would leave your servers. It is an opt-in tool in phase 6 (official domains only), if the school wants it.

## What we measure, and what we cannot

Pass-1 evals are proxies: one primary step, actionable wording, sourced dates, grounded reasons, traceable figures, single-step replies, chat agreeing with Home, a roadmap that is current and keeps progress. They show the machinery works. Only students can show it helps. The pilot phase measures, without storing what students wrote: how often a shown step is marked done, how often students return, and a one-tap "I knew what to do next" answer. Three items in phase 3 can only be confirmed by you: that students (or the school counselor standing in) could say what to do next without help, that every deadline was checked against its official source this term, and that the resource checker was run and its report reviewed.

## Deliberately not here

No feeds of tips, no streaks or guilt, no long lists, no promises about admission, money or jobs.

## Privacy the student controls (memory and staff)

- The counselor remembers past chats, including hard moments, so it can be warmer. It uses those only for tone and care, and does not bring them up unless the student does. No suggested facts are made from a hard moment.
- Any verified school staff member sees the student's confirmed career facts list only if the student turns on sharing in Profile (off by default). Staff can already see interests from the profile; the switch shares the confirmed facts list. Staff never see chats, summaries or memory. A word filter hides facts that look personal (health, family, sexuality or gender, religion, immigration, justice, abuse, money). It fails safe but is not a guarantee, so the copy says "hidden", not "never".
- Memory is kept until the student forgets it (no time limit by default). Students can forget one memory or everything.
- OPEN (COPPA): for students under 13, the school must set a retention limit or confirm all students are 13+. Pending the person's decision.
