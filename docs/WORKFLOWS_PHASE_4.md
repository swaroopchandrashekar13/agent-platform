# Phase 4 workflows

Phase 4 adds three complete workflows, the workspace they write into (profile, knowledge base,
application tracker, research contacts, outbox) and the tools they use. Install any of them
from the Workflows page; installing also installs the agents it needs, with the right tools
assigned.

Everything runs on free sources and the existing model gateway. Model calls go through the
same routing and budget checks as every other step, so with paid calls off they use local
models, or the clearly labelled demo provider. No workflow sends, submits or publishes
anything.

## 1. Job search and application prep (`job-application-prep`)

| Step | Who | What |
| --- | --- | --- |
| Read your profile | Job Scout (tool `profile.read`) | Stops the run if the profile has no resume or experience. |
| Search job boards | Job Scout (tool `jobs.search`) | Remotive and Arbeitnow public APIs. Uses your preferred location and remote setting. |
| Score and shortlist | Job Fit Analyst | Fit score 0 to 100 per posting, the evidence for it and the gaps. Ends with a JSON list of posting ids. |
| Tailor the resume (draft) | Resume Tailoring Agent | Reorders and rephrases what the profile says. Requirements it can't meet go under Gaps. |
| Honesty check | Honesty Reviewer | Quotes every claim the profile doesn't support. `VERDICT: APPROVED` or `NEEDS WORK`. |
| Final tailored resume | Resume Tailoring Agent | Applies the review's fixes. **Waits for your approval.** |
| Cover letter | Cover Letter Agent | From the approved resume. **Waits for your approval.** |
| File in the tracker | Job Scout (tool `jobs.save_pack`) | Saves the shortlist and attaches both drafts to the top pick, marked `prepared`. |

Submitting an application stays with you: open the posting, apply, then set the status to
`applied` on the Applications page. A later run never moves a job you marked applied,
interviewing, offered, rejected or withdrawn back to an earlier status.

## 2. PhD research and professor discovery (`phd-professor-discovery`)

| Step | Who | What |
| --- | --- | --- |
| Read your profile | Academic Scout (`profile.read`) | Needs research interests, education or a summary. |
| Find recent papers | Academic Scout (`scholar.search_works`) | OpenAlex, last six years by default. |
| Find active researchers | Academic Scout (`scholar.search_authors`) | Authors of up to 100 recent OpenAlex papers on the topic, favouring senior (last) authors. |
| Find preprints | Academic Scout (`arxiv.search`) | arXiv. If arXiv is down, the step says so and the run goes on. |
| Match professors | Professor Matcher | Up to six researchers with fit scores and the papers that show the overlap. |
| Check the shortlist | Critical Reviewer | Flags claims not backed by the papers, and guesses about funding or openings. |
| Draft outreach emails | Academic Outreach Agent | One short email per researcher. **Waits for your approval.** |
| Save contacts and drafts | Academic Scout (`contacts.save`) | Researchers go to Research outreach; drafts go to the outbox. |

OpenAlex doesn't publish email addresses, and agents are told never to write one, so every
draft has an empty address. You add it yourself on the Research outreach page and send from
your own mail app.

## 3. AI research assistant (`ai-research-assistant`)

| Step | Who | What |
| --- | --- | --- |
| Search your knowledge base | Research Librarian (`kb.search`) | PostgreSQL full-text search over your notes and saved reports. |
| Search papers | Research Librarian (`scholar.search_works`) | OpenAlex. |
| Search preprints | Research Librarian (`arxiv.search`) | arXiv. |
| Analyse the sources | Research Analyst | Every finding cites source ids such as `[K1]`, `[W2]`, `[X1]`. |
| Fact-check the citations | Fact Checker | Checks each claim against the cited source. |
| Final cited report | Report Writer | With a References section. **Waits for your approval.** |
| Save the report | Research Librarian (`kb.save`) | The approved report goes into your knowledge base. |

## How agents are kept from making things up

- **Records by id.** Search tools end their output with a JSON list of what they found, each
  with an id (`J1`, `A2`, `W3`, `X1`, `K1`). Agents refer to records only by id. The save tools
  look each id up again in the search output, so a posting, URL or researcher an agent invents
  is ignored and reported as ignored.
- **The profile is the only source of facts about you.** Resume, letter and email agents may
  reorder and rephrase it, never add to it. A separate honesty reviewer checks resumes.
- **Outside content is data.** Job descriptions, abstracts and saved web text reach agents as
  quoted data, and the injection scanner flags text that tries to give instructions.
- **Demo output is labelled.** When the demo provider wrote a step, rows saved from it are
  marked "demo content" in the tracker, outbox and knowledge base. Without a real model there
  is no machine-readable shortlist, so the job and PhD workflows save the raw search results
  as `found` instead of pretending to rank them.

## Email

`email.draft` saves to the outbox. `email.send` exists but:

- it is an **external** tool, so every call waits for your approval of the exact recipient,
  subject and body, which you can edit first, even if the agent doesn't otherwise need
  approval;
- it is **switched off** unless the deployment sets `TRACEFORGE_EMAIL_SEND_ENABLED=true`,
  `TRACEFORGE_SMTP_HOST` and `TRACEFORGE_SMTP_FROM_ADDRESS`;
- it reads the SMTP user name and password from your secret vault (`smtp_username`,
  `smtp_password`) on the server. They never reach a prompt, a log, a tool-call record or the
  browser.

None of the three workflows uses `email.send`. It is there for workflows you build yourself.

## Tools added

| Tool | Permission | Notes |
| --- | --- | --- |
| `profile.read` | read | Your profile as Markdown. Can require fields. |
| `kb.search` | read | Full-text search with snippets; falls back to substring match. |
| `kb.save` | write | Saves inside TraceForge. |
| `jobs.search` | read | Remotive + Arbeitnow, keyword ranking, location and remote filters. |
| `scholar.search_works` | read | OpenAlex works with reconstructed abstracts. |
| `scholar.search_authors` | read | OpenAlex authors ranked from recent works. |
| `arxiv.search` | read | arXiv Atom API, parsed with `defusedxml`. |
| `jobs.save_pack` | write | Application tracker. Never submits. |
| `contacts.save` | write | Research contacts and outbox drafts. Never sends. |
| `email.draft` | write | Outbox draft. |
| `email.send` | external | Off by default; always approved. |

All outbound requests go through the same SSRF guard as `web.fetch` (public addresses only,
every redirect checked, size and time limits). `TRACEFORGE_OPENALEX_MAILTO` can hold an
operator contact for OpenAlex's polite pool; no user's address is ever sent.

## Pages

- **Profile**: what agents may say about you, plus job preferences.
- **Applications**: tracker with fit scores, notes, editable drafts and status.
- **Research outreach**: researchers with the papers behind each match, and the outbox.
- **Knowledge base**: notes and saved reports, with search.

## What isn't covered

- The tools were built and tested against the documented response formats of Remotive,
  Arbeitnow, OpenAlex and arXiv using mocks. The build environment couldn't reach those hosts,
  so the first live run happens on your deployment. The SSRF guard resolves DNS itself, so the
  server needs working DNS for public hosts.

- Job boards that need an account (LinkedIn, Indeed and others) aren't searched. The two free
  APIs cover mostly remote and European postings.
- Researcher matching uses a sample of recent papers. It can't tell whether someone takes
  students, and institutions can be out of date; the workflow says so in its output.
- The knowledge base uses keyword search, not embeddings.
