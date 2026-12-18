"""Built-in workflow templates. Installing one also installs any agent templates it needs."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class TemplateStep:
    key: str
    title: str
    agent_template: str
    instructions: str = ""
    depends_on: tuple[str, ...] = ()
    required_sections: tuple[str, ...] = ()
    max_retries: int = 1
    run_if: dict | None = None
    kind: str = "agent"  # "agent" or "tool"
    tool: str | None = None
    tool_args: dict | None = None
    requires_approval: bool = False


@dataclass(frozen=True)
class WorkflowTemplate:
    key: str
    name: str
    description: str
    steps: tuple[TemplateStep, ...]
    budget_limit_usd: Decimal = Decimal("0.50")
    final_output: str = "join"
    example_objective: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def agent_templates(self) -> list[str]:
        return sorted({s.agent_template for s in self.steps})


RESEARCH_REPORT = WorkflowTemplate(
    key="research-report",
    name="Research report (multi-agent)",
    description=(
        "Two research agents look at the topic from opposite angles in parallel, a reviewer "
        "critiques both, and a writer turns everything into one final report."
    ),
    steps=(
        TemplateStep(
            key="opportunities",
            title="Research: opportunities and benefits",
            agent_template="research-brief",
            instructions="Focus on the benefits, opportunities and strongest arguments for.",
            required_sections=("## Summary", "## Key points"),
        ),
        TemplateStep(
            key="risks",
            title="Research: risks and limitations",
            agent_template="research-brief",
            instructions="Focus on the risks, costs, limitations and strongest arguments against.",
            required_sections=("## Summary", "## Key points"),
        ),
        TemplateStep(
            key="review",
            title="Critical review of both briefs",
            agent_template="critical-reviewer",
            instructions="Review both research briefs together.",
            depends_on=("opportunities", "risks"),
            required_sections=("VERDICT:",),
        ),
        TemplateStep(
            key="report",
            title="Final report",
            agent_template="report-writer",
            instructions="Write the final report from both briefs and the review.",
            depends_on=("opportunities", "risks", "review"),
            required_sections=("## Executive summary",),
        ),
    ),
    final_output="report",
    example_objective=(
        "Should a five-person support team use retrieval-augmented generation or fine-tuning "
        "for its help-desk assistant?"
    ),
)

# ---------------------------------------------------------------- Phase 4 workflows

JOB_APPLICATION_PREP = WorkflowTemplate(
    key="job-application-prep",
    name="Job search and application prep",
    description=(
        "Searches free public job boards for roles that match your objective and profile, "
        "scores the best fits, tailors your resume to the top match without inventing "
        "anything, checks it for honesty, writes a cover letter and files everything in the "
        "application tracker. You approve the resume and the letter. Nothing is submitted: "
        "applying stays with you."
    ),
    steps=(
        TemplateStep(
            key="profile",
            title="Read your profile",
            agent_template="job-scout",
            kind="tool",
            tool="profile.read",
            tool_args={"required_any": ["resume_text", "experience"]},
            max_retries=0,
        ),
        TemplateStep(
            key="search",
            title="Search job boards",
            agent_template="job-scout",
            kind="tool",
            tool="jobs.search",
            tool_args={"query": "{objective}", "limit": 15},
            depends_on=("profile",),
        ),
        TemplateStep(
            key="shortlist",
            title="Score and shortlist postings",
            agent_template="fit-analyst",
            instructions="Score the postings in the search results against the profile.",
            depends_on=("profile", "search"),
            required_sections=("## Shortlist", "```json"),
        ),
        TemplateStep(
            key="resume_draft",
            title="Tailor the resume (first draft)",
            agent_template="resume-tailor",
            instructions="Tailor the resume to the first posting on the shortlist.",
            depends_on=("profile", "search", "shortlist"),
            required_sections=("## Tailored resume", "## Gaps"),
        ),
        TemplateStep(
            key="honesty",
            title="Honesty check of the resume",
            agent_template="honesty-reviewer",
            instructions="Check the tailored resume against the candidate profile.",
            depends_on=("profile", "resume_draft"),
            required_sections=("VERDICT:",),
        ),
        TemplateStep(
            key="resume",
            title="Final tailored resume",
            agent_template="resume-tailor",
            instructions=(
                "Apply every required fix from the honesty review to the first draft and "
                "return the complete final version. Remove anything the review marked as "
                "unsupported."
            ),
            depends_on=("profile", "search", "shortlist", "resume_draft", "honesty"),
            required_sections=("## Tailored resume", "## Gaps"),
            requires_approval=True,
        ),
        TemplateStep(
            key="cover_letter",
            title="Cover letter",
            agent_template="cover-letter-writer",
            instructions="Write the cover letter for the same posting as the final resume.",
            depends_on=("profile", "search", "shortlist", "resume"),
            required_sections=("## Cover letter",),
            requires_approval=True,
        ),
        TemplateStep(
            key="save",
            title="File in the application tracker",
            agent_template="job-scout",
            kind="tool",
            tool="jobs.save_pack",
            tool_args={
                "search": "{steps.search}",
                "shortlist": "{steps.shortlist}",
                "resume": "{steps.resume}",
                "cover_letter": "{steps.cover_letter}",
            },
            depends_on=("search", "shortlist", "resume", "cover_letter"),
        ),
    ),
    final_output="save",
    example_objective="Senior Python backend engineer roles, remote, with FastAPI and PostgreSQL",
)

PHD_PROFESSOR_DISCOVERY = WorkflowTemplate(
    key="phd-professor-discovery",
    name="PhD research and professor discovery",
    description=(
        "Finds recent papers and active researchers on your research topic (OpenAlex and "
        "arXiv, both free), matches them with your interests, has a reviewer check every claim, "
        "and drafts a first email to each shortlisted professor. You approve the drafts; they "
        "are saved to the outbox without email addresses and nothing is sent."
    ),
    steps=(
        TemplateStep(
            key="profile",
            title="Read your profile",
            agent_template="academic-scout",
            kind="tool",
            tool="profile.read",
            tool_args={"required_any": ["research_interests", "education", "summary"]},
            max_retries=0,
        ),
        TemplateStep(
            key="papers",
            title="Find recent papers",
            agent_template="academic-scout",
            kind="tool",
            tool="scholar.search_works",
            tool_args={"query": "{objective}", "limit": 15},
            depends_on=("profile",),
        ),
        TemplateStep(
            key="researchers",
            title="Find active researchers",
            agent_template="academic-scout",
            kind="tool",
            tool="scholar.search_authors",
            tool_args={"query": "{objective}", "limit": 15},
            depends_on=("profile",),
        ),
        TemplateStep(
            key="preprints",
            title="Find preprints",
            agent_template="academic-scout",
            kind="tool",
            tool="arxiv.search",
            tool_args={"query": "{objective}", "limit": 10, "soft_fail": True},
            depends_on=("profile",),
        ),
        TemplateStep(
            key="shortlist",
            title="Match professors to your interests",
            agent_template="professor-matcher",
            instructions="Shortlist the researchers who best match the student's interests.",
            depends_on=("profile", "papers", "researchers", "preprints"),
            required_sections=("## Shortlist", "```json"),
        ),
        TemplateStep(
            key="review",
            title="Check the shortlist against the sources",
            agent_template="critical-reviewer",
            instructions=(
                "Check that every claim about each researcher in the shortlist is backed by the "
                "researcher and paper data. Flag guesses about funding, openings or seniority."
            ),
            depends_on=("papers", "researchers", "shortlist"),
            required_sections=("VERDICT:",),
        ),
        TemplateStep(
            key="outreach",
            title="Draft outreach emails",
            agent_template="outreach-writer",
            instructions=(
                "Draft one email per shortlisted researcher. Leave out anyone the review says "
                "is not supported by the data."
            ),
            depends_on=("profile", "researchers", "shortlist", "review"),
            required_sections=("## Drafts", "```json"),
            requires_approval=True,
        ),
        TemplateStep(
            key="save",
            title="Save contacts and drafts",
            agent_template="academic-scout",
            kind="tool",
            tool="contacts.save",
            tool_args={
                "authors": "{steps.researchers}",
                "shortlist": "{steps.shortlist}",
                "outreach": "{steps.outreach}",
            },
            depends_on=("researchers", "shortlist", "outreach"),
        ),
    ),
    final_output="join",
    example_objective="Graph neural networks for drug discovery, PhD positions starting 2027",
)

AI_RESEARCH_ASSISTANT = WorkflowTemplate(
    key="ai-research-assistant",
    name="AI research assistant",
    description=(
        "Answers a research question from your knowledge base, OpenAlex papers and arXiv "
        "preprints, cites every claim by source, has a fact checker verify the citations, and "
        "saves the approved report back to your knowledge base."
    ),
    steps=(
        TemplateStep(
            key="notes",
            title="Search your knowledge base",
            agent_template="research-librarian",
            kind="tool",
            tool="kb.search",
            tool_args={"query": "{objective}", "limit": 8},
        ),
        TemplateStep(
            key="papers",
            title="Search papers",
            agent_template="research-librarian",
            kind="tool",
            tool="scholar.search_works",
            tool_args={"query": "{objective}", "limit": 12, "soft_fail": True},
        ),
        TemplateStep(
            key="preprints",
            title="Search preprints",
            agent_template="research-librarian",
            kind="tool",
            tool="arxiv.search",
            tool_args={"query": "{objective}", "limit": 8, "soft_fail": True},
        ),
        TemplateStep(
            key="analysis",
            title="Analyse the sources",
            agent_template="research-analyst",
            instructions="Answer the research question from the gathered sources.",
            depends_on=("notes", "papers", "preprints"),
            required_sections=("## Answer", "## Findings"),
        ),
        TemplateStep(
            key="fact_check",
            title="Fact-check the citations",
            agent_template="fact-checker",
            instructions="Check every finding against the sources it cites.",
            depends_on=("notes", "papers", "preprints", "analysis"),
            required_sections=("VERDICT:",),
        ),
        TemplateStep(
            key="report",
            title="Final cited report",
            agent_template="report-writer",
            instructions=(
                "Write the final report from the analysis, applying every fix from the fact "
                "check. Keep the source ids on each claim and finish with '## References': "
                "one line per cited id with its title and link, copied from the sources."
            ),
            depends_on=("notes", "papers", "preprints", "analysis", "fact_check"),
            required_sections=("## Executive summary", "## References"),
            requires_approval=True,
        ),
        TemplateStep(
            key="save",
            title="Save the report to your knowledge base",
            agent_template="research-librarian",
            kind="tool",
            tool="kb.save",
            tool_args={
                "title": "Research report: {objective}",
                "content": "{steps.report}",
                "source_kind": "run_output",
                "tags": ["research-assistant"],
            },
            depends_on=("report",),
        ),
    ),
    final_output="report",
    example_objective=(
        "What are the most effective techniques for reducing hallucinations in "
        "retrieval-augmented generation?"
    ),
)


YOUTUBE_VIDEO_PIPELINE = WorkflowTemplate(
    key="youtube-video-pipeline",
    name="YouTube video pipeline",
    description=(
        "Researches a topic from your notes and similar videos, plans the angle, writes and "
        "reviews a script for your approval, then narrates it, renders a 1080p slide video with "
        "subtitles and makes a thumbnail. Everything stays in TraceForge until you publish."
    ),
    steps=(
        TemplateStep(
            key="brief",
            title="Start the video project",
            agent_template="video-producer",
            kind="tool",
            tool="video.create",
            tool_args={"topic": "{objective}"},
        ),
        TemplateStep(
            key="notes",
            title="Search your knowledge base",
            agent_template="content-researcher",
            kind="tool",
            tool="kb.search",
            tool_args={"query": "{objective}", "limit": 6},
        ),
        TemplateStep(
            key="similar",
            title="Look at similar YouTube videos",
            agent_template="content-researcher",
            kind="tool",
            tool="youtube.search",
            tool_args={"query": "{objective}", "limit": 10, "soft_fail": True},
        ),
        TemplateStep(
            key="plan",
            title="Plan audience, angle and outline",
            agent_template="content-strategist",
            instructions="Plan the video for this topic.",
            depends_on=("notes", "similar"),
            required_sections=("## Angle", "## Outline"),
        ),
        TemplateStep(
            key="draft",
            title="Write the script",
            agent_template="scriptwriter",
            instructions="Write the script from the plan.",
            depends_on=("plan",),
        ),
        TemplateStep(
            key="review",
            title="Review the script",
            agent_template="script-reviewer",
            instructions="Review the draft script against the plan and its facts.",
            depends_on=("plan", "draft"),
            required_sections=("VERDICT:",),
        ),
        TemplateStep(
            key="script",
            title="Final script for your approval",
            agent_template="scriptwriter",
            instructions=(
                "Rewrite the draft applying every required fix from the review. Keep the same "
                "format: Markdown scenes, then the one JSON block."
            ),
            depends_on=("draft", "review"),
            requires_approval=True,
        ),
        TemplateStep(
            key="save_script",
            title="Split the script into scenes",
            agent_template="video-producer",
            kind="tool",
            tool="video.save_script",
            tool_args={"script": "{steps.script}"},
            depends_on=("brief", "script"),
        ),
        TemplateStep(
            key="voice",
            title="Record the voice-over",
            agent_template="video-producer",
            kind="tool",
            tool="media.voiceover",
            tool_args={"engine": "flite", "voice": "slt"},
            depends_on=("save_script",),
        ),
        TemplateStep(
            key="render",
            title="Render the video and subtitles",
            agent_template="video-producer",
            kind="tool",
            tool="media.render",
            tool_args={"burn_subtitles": False},
            depends_on=("voice",),
        ),
        TemplateStep(
            key="thumbnail",
            title="Make the thumbnail",
            agent_template="video-producer",
            kind="tool",
            tool="media.thumbnail",
            tool_args={},
            depends_on=("save_script",),
        ),
        TemplateStep(
            key="package",
            title="Package for publishing",
            agent_template="video-producer",
            kind="tool",
            tool="video.summary",
            tool_args={},
            depends_on=("render", "thumbnail"),
        ),
    ),
    final_output="package",
    budget_limit_usd=Decimal("1.00"),
    example_objective="How transformers read text, explained for curious beginners",
)

# Installed on demand by the Videos page's Publish button; one tool step that always waits for
# approval. The run's tool arguments are filled in from the video when the run is queued.
YOUTUBE_PUBLISH = WorkflowTemplate(
    key="youtube-publish",
    name="Publish a video to YouTube",
    description=(
        "Uploads one finished video to your channel. It always stops for your approval of the "
        "exact title, description, tags and privacy first. Start it from the Videos page."
    ),
    steps=(
        TemplateStep(
            key="publish",
            title="Upload to YouTube",
            agent_template="youtube-publisher",
            kind="tool",
            tool="youtube.publish",
            tool_args={},
            max_retries=0,
        ),
    ),
    final_output="publish",
    budget_limit_usd=Decimal("0.05"),
    extra={"hidden": True},
)


WORKFLOW_TEMPLATES: dict[str, WorkflowTemplate] = {
    t.key: t
    for t in [
        RESEARCH_REPORT,
        JOB_APPLICATION_PREP,
        PHD_PROFESSOR_DISCOVERY,
        AI_RESEARCH_ASSISTANT,
        YOUTUBE_VIDEO_PIPELINE,
        YOUTUBE_PUBLISH,
    ]
}
