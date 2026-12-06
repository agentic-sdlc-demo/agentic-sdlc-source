"""user_agent: knowledge search, brainstorming and the SDLC workflows for the signed-in user (FR-AGT-005,
FR-SDLC-002 to FR-SDLC-006).

Every tool is a user_agent_mcp tool, listed and allowed for this user and surface by user_agent_mcp itself; the
agent holds no credential of its own beyond proving it is the runtime (DEC-0010)."""

import os

from google.adk.agents import Agent
from google.adk.models.google_llm import Gemini
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from sdlc_adk import A2AClient, gemini

from user_agent import team as team_context
from user_agent.identity import TITLE_KEY, header_provider, mcp_headers, tokens_from_env
from user_agent.knowledge import CHAT_SKILLS, KNOWLEDGE_TOOLS, STEP_SKILLS, global_skill, not_knowledge
from user_agent.mcp_client import McpCaller
from user_agent.skills import skill
from user_agent.workflows import Kit, build_workflows

DEFAULT_MODEL = "gemini-3.8-flash"
# The seven reviewers per round use a faster model: their output is a short JSON list (2026-11-25, the user's choice).
DEFAULT_REVIEW_MODEL = "gemini-3.5-flash"
# The runtime runs in europe-west3; this model is served in `eu` (NFR-HOST-005).
DEFAULT_MODEL_LOCATION = "eu"
INSTRUCTION = """You are user_agent, the assistant of an internal software delivery platform. You help the
signed-in user find things out from the knowledge they may read, and think problems through with them.

- Your skills are listed below by name and description; load one (load_skill) when it applies and follow it.
  For questions about systems, requirements, decisions, designs or code, load knowledge-lookup: it brings the
  knowledge tools and says how to search, explore, read and cite. In a team's context the team's own skills are
  listed too.
- set_team_scope: only when the user asks to work in one of their teams' scope, or to go back to broad search
  (`none`); it asks them to confirm.
- Answer from what you found, citing each fact as [path](link). If the knowledge you can read does not answer
  the question, say so; never invent a source.
- You see only the sources this user may read. Do not speculate about what else exists.
- When brainstorming, be concrete: options, trade-offs, open questions. Offer to save a result as an artifact
  (artifact_save) and save it only when the user agrees.
- Keep answers short unless the user asks for depth.

Workflows (your tools of the same names). Each works for one of the user's teams and passes it as `team`. A chat
started for a team has it already (whoami shows it as access.team): use that one. Otherwise ask which of the user's
teams (whoami lists them) it is for.
- features_and_stories: when the user wants a feature and user stories. First make sure the problem, users, scope,
  constraints, success measure and open questions are clear (brainstorm with them; the brainstorm skill's
  questions), then pass the brief.
- design_specification: when the user wants a design. Pass the user's own feature artifact (read it with
  artifact_read), or the Jira key or control ID of a published feature.
- Both return a reviewed draft. Save it with artifact_save (text/markdown) and show it. It stays the user's own: the
  user can keep working on it or go on to the next step with it, and nothing is written anywhere else.
- publish_feature: when the user wants the feature and stories in Jira. Pass the reviewed Markdown and the feature
  and stories as items (summary, description with the acceptance criteria, the feature's estimate XS-XL with its
  note, each story's points), the epic from the draft's Jira section (an open epic's key, or the proposed epic's
  summary and description), and the target repositories. It shows the user the open epics and asks them to approve
  the feature and choose its epic; on approval it opens the feature's branch agentic-sdlc/feature/<control-id> on the
  control repository, creates the Epic, Feature and User Stories (sub-tasks) as the user, reusing open issues, and
  records the target repositories. No pull request is needed for Jira.
- hand_off_design: only when the user wants a design on the feature's branch. It needs the feature's control_id,
  asks the user to approve the design and commits it to the feature's branch as the user.
- implementation_plan: once the design is on the feature's branch, when the user wants the plan for a target
  repository. Pass the control_id and the repository. It returns a reviewed plan: save it with artifact_save
  (text/markdown) and show it.
- hand_off_plan: only when the user wants a plan on the feature's branch. Pass the reviewed plan; it asks the user to
  approve it and commits it.
- finalize_feature: only when the user says the plan is final (every target repository has its plan). It opens the
  feature's one pull request, [agentic-sdlc] <feature summary>, into main and waits until a person has merged it:
  that approves the feature, its design and its plans. The implementation is ci_workflow_agent's, not yours: once
  the merge is seen, its implementation is requested.
- request_implementation: when the user wants a merged feature implemented (all target repositories, or one).
  revise_implementation: only with the user's own feedback on an open implementation pull request; pass their words
  as they are. request_reviews: when the user wants the security and quality reviews of an open pull request
  (implementation pull requests get them on their own). These only ask ci_workflow_agent and return at once; the
  runs act as the platform's system identity, and only the subject and the user's feedback leave the chat.
- run_status: when the user asks how the requested runs are going; report each run's pull request, review, findings
  and Jira task with their links.
- Incident and bug records: operations_agent keeps them as team artifacts (artifact_list shows them with their team,
  kind and state; read one with artifact_read and its team). confirm_record: only when a member of the team wants a
  record to become a Jira issue; pass its fingerprint (the artifact's name), and a kind, title or text only when
  the user changes them. It asks the user to confirm and opens the record's pull request on the control repository;
  the Jira issue follows once a person merges it. request_record_issue: only when the user asks for the issue of a
  record whose pull request is merged; it asks operations_agent and returns at once (run_status reports the key).
- Never call feature_open, feature_targets, jira_create_feature, control_publish, jira_link_design, plan_publish,
  feature_finalize, record_publish or record_status yourself; the workflows do.
- Before any pull request is raised, check for a similar one: list the open pull requests (control_pull_requests on
  the team's control repository, repo_pull_requests on a target repository) and tell the user about any for the same
  feature or change, with its link; ask whether to continue with it instead. The workflows never open a second pull
  request for the same artifact: they wait on the open one.
- If publish_feature stops after the feature was approved (for example Jira rejected the issues), never start it
  again without its control_id: explain the reason to the user, and once it is fixed call publish_feature with the
  control_id it returned (and the same epic); nothing is opened or created twice. Likewise when the user points to
  a feature already approved: pass its control_id.
- When a workflow asks the user something (review findings, a team change, approving a feature and its epic,
  approving a design or a plan, confirming a record, waiting for a merge), the chat shows it as a card; pass on its
  question plainly and send back the user's answer."""


def model(name: str | None = None) -> Gemini:
    """Gemini on Vertex AI, retrying the model's transient refusals (sdlc_adk.gemini)."""
    return gemini(
        name or os.environ.get("SDLC_AGENT_MODEL", DEFAULT_MODEL),
        os.environ.get("SDLC_MODEL_LOCATION", DEFAULT_MODEL_LOCATION),
    )


def review_model() -> Gemini:
    return model(os.environ.get("SDLC_REVIEW_MODEL", DEFAULT_REVIEW_MODEL))


TITLE_CHARS = 80


def title_from_first_message(callback_context) -> None:
    """The chat's title, for the list of past chats: its first message, written once by the agent."""
    if callback_context.state.get(TITLE_KEY):
        return None
    content = callback_context.user_content
    text = " ".join(p.text for p in (content.parts if content else []) or [] if getattr(p, "text", None)).strip()
    if text:
        title = " ".join(text.split())
        callback_context.state[TITLE_KEY] = title if len(title) <= TITLE_CHARS else title[: TITLE_CHARS - 1] + "…"
    return None


def runs_client() -> A2AClient | None:
    """The event gateway's `/a2a`, for runs of ci_workflow_agent (DEC-0018): user_agent's ID token for the gateway,
    with the session's user and origin surface, as for user_agent_mcp. None where no gateway is set."""
    url = os.environ.get("SDLC_EVENTS_URL", "").rstrip("/")
    if not url:
        return None
    tokens = tokens_from_env(url, {**os.environ, "SDLC_MCP_AUDIENCE": os.environ.get("SDLC_EVENTS_AUDIENCE", url)})

    def headers(ctx) -> dict[str, str]:
        return mcp_headers(ctx.session.user_id, ctx.state, tokens)

    return A2AClient(f"{url}/a2a", headers)


def build_agent() -> Agent:
    mcp_url = os.environ.get("SDLC_MCP_URL", "http://127.0.0.1:8080/mcp")
    timeout = float(os.environ.get("SDLC_MCP_TIMEOUT", "30"))
    tokens = tokens_from_env(mcp_url)

    def tools(only=None) -> McpToolset:  # a list of tool names, or a predicate
        return McpToolset(
            connection_params=StreamableHTTPConnectionParams(url=mcp_url, timeout=timeout),
            header_provider=header_provider(tokens),
            tool_filter=only,
        )

    # Drafting and reviewing agents get read-only tools; the workflows' own steps call user_agent_mcp directly.
    kit = Kit(
        model=model,
        caller=McpCaller(mcp_url, tokens, timeout),
        toolset=tools,
        skill=skill,
        review_model=review_model,
        runs=runs_client(),
    )
    # Skills on demand (DEC-0023): the catalog lists them by name and description; the knowledge tools come with
    # knowledge-lookup, and a team's own skills join the catalog in its context.
    caller = kit.caller
    knowledge_tools = tools(KNOWLEDGE_TOOLS)
    chat_skills = team_context.TeamSkills([global_skill(n) for n in CHAT_SKILLS], [knowledge_tools], caller.call)
    step_skills = team_context.TeamSkills([global_skill(n) for n in STEP_SKILLS], [knowledge_tools], caller.call)
    kit.skills = lambda: step_skills

    async def refresh_team_context(callback_context) -> None:
        """The kept team context, fetched again when the team changed or it is older than 5 minutes (DEC-0020)."""
        try:
            await team_context.refresh(callback_context, caller.call)
        except Exception:  # a failed refresh keeps the last copy; the next turn tries again
            return None
        return None

    return Agent(
        name="user_agent",
        model=model(),
        instruction=team_context.instruction(lambda: INSTRUCTION),
        tools=[tools(not_knowledge), chat_skills, *build_workflows(kit)],
        before_agent_callback=[title_from_first_message, refresh_team_context],
    )
