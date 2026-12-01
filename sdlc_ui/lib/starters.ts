// Home-screen starter suggestions and prompt assembly. No React: unit-tested in tests/starters.test.ts.
//
// A starter is offered only when the user may use every tool its workflow starts from (`needs`), in the scope it
// is for: the tools come from user_agent_mcp's effective access (/api/me, with `?team=` for a team's scope), which
// configuration declares. This only hides dead ends; user_agent_mcp still authorizes every call.

export type StarterIconName =
  | "grid"
  | "document"
  | "code"
  | "book"
  | "git-branch"
  | "shield"
  | "search"
  | "bolt";

export type StarterSuggestion = {
  id: string;
  title: string;
  /** Intent prefix sent together with the user's context once they provide it. */
  prompt: string;
  /** Tailored input placeholder asking for the specific context this suggestion needs. */
  contextPlaceholder: string;
  /** Short cue shown beside the attached suggestion chip in the composer. */
  contextHint: string;
  icon: StarterIconName;
  /** The tools the starter's workflow starts from; all of them must be in the user's access for the scope. */
  needs: readonly string[];
};

/** The starters the user may use in this scope; unknown access (`null`) offers none. */
export function startersFor(team: string | null, tools: readonly string[] | null): StarterSuggestion[] {
  if (!tools) return [];
  const allowed = new Set(tools);
  return allStarters(team).filter((s) => s.needs.every((t) => allowed.has(t)));
}

function allStarters(team: string | null): StarterSuggestion[] {
  if (team) {
    return [
      {
        id: "draft-features",
        title: "Draft features & stories",
        prompt: `Let's draft a feature and its user stories for ${team}.`,
        contextPlaceholder: "Describe the feature goal, target users, or problem to solve…",
        contextHint: "Add feature context to start",
        icon: "grid",
        needs: ["artifact_save", "control_publish"],
      },
      {
        id: "draft-design",
        title: "Draft a design",
        prompt: `Let's draft a design specification for ${team}.`,
        contextPlaceholder: "Describe the component, requirements, or technical constraints…",
        contextHint: "Add design context to start",
        icon: "document",
        needs: ["artifact_save", "control_publish"],
      },
      {
        id: "design-from-jira",
        title: "Design from a Jira feature",
        prompt: `Draft a design from a Jira feature of ${team}.`,
        contextPlaceholder: "Enter the Jira feature key (e.g. PAY-142) and any scope notes…",
        contextHint: "Add Jira key or details to start",
        icon: "code",
        needs: ["jira_get_issue", "artifact_save", "control_publish"],
      },
      {
        id: "implementation-plan",
        title: "Implementation plan",
        prompt: `Let's draft an implementation plan for ${team}.`,
        contextPlaceholder: "Name the Jira feature key or design artifact to plan for…",
        contextHint: "Add feature or design ref to start",
        icon: "bolt",
        needs: ["plan_publish"],
      },
      {
        id: "review-pr",
        title: "Review a pull request",
        prompt: `Request security and quality reviews for a pull request of ${team}.`,
        contextPlaceholder: "Paste the pull request URL or repository and PR number…",
        contextHint: "Add PR link or number to start",
        icon: "shield",
        needs: ["repo_pull_requests"],
      },
      {
        id: "revise-pr",
        title: "Revise a pull request",
        prompt: `Revise an open implementation pull request for ${team}.`,
        contextPlaceholder: "Share the PR link and the changes or feedback to apply…",
        contextHint: "Add PR and feedback to start",
        icon: "git-branch",
        needs: ["control_status"],
      },
      {
        id: "request-implementation",
        title: "Request implementation",
        prompt: `Request implementation for a merged feature of ${team}.`,
        contextPlaceholder: "Provide the merged feature PR or Jira feature key…",
        contextHint: "Add merged PR or Jira key to start",
        icon: "code",
        needs: ["control_status"],
      },
      {
        id: "explore-team-knowledge",
        title: "Explore team knowledge",
        prompt: `Search ${team} knowledge.`,
        contextPlaceholder: "Ask about a requirement, decision, service, or repository…",
        contextHint: "Add a question or topic to start",
        icon: "book",
        needs: ["knowledge_search"],
      },
    ];
  }

  return [
    {
      id: "explore-knowledge",
      title: "Explore knowledge",
      prompt: "Search knowledge.",
      contextPlaceholder: "Enter a requirement (e.g. FR-AUTHZ-004), decision, or topic…",
      contextHint: "Add a topic or ID to start",
      icon: "book",
      needs: ["knowledge_search"],
    },
    {
      id: "draft-features",
      title: "Draft requirements",
      prompt: "Let's draft a feature and its user stories.",
      contextPlaceholder: "Describe the feature idea, scope, and team context…",
      contextHint: "Add feature context to start",
      icon: "grid",
      needs: ["artifact_save"],
    },
    {
      id: "draft-design",
      title: "Draft a design",
      prompt: "Let's draft a design specification.",
      contextPlaceholder: "Describe the system or feature to design and any constraints…",
      contextHint: "Add design context to start",
      icon: "document",
      needs: ["artifact_save"],
    },
    {
      id: "review-pr",
      title: "Review a pull request",
      prompt: "Request security and quality reviews for a pull request.",
      contextPlaceholder: "Paste the pull request URL or repository and PR number…",
      contextHint: "Add PR link or number to start",
      icon: "git-branch",
      needs: ["repo_pull_requests"],
    },
    {
      id: "search-jira",
      title: "Find Jira issues",
      prompt: "Search Jira issues.",
      contextPlaceholder: "Describe the feature, epic, bug, or Jira key to look up…",
      contextHint: "Add search details to start",
      icon: "search",
      needs: ["jira_search"],
    },
  ];
}

/**
 * Combine an optional selected suggestion with the user's context.
 * Always returns an empty string when the user has not provided context,
 * preventing a session from starting with only a suggestion selected.
 */
export function buildStarterMessage(starter: StarterSuggestion | null, context: string): string {
  const trimmed = context.trim();
  if (!trimmed) return "";
  if (!starter) return trimmed;
  return `${starter.prompt}\n\n${trimmed}`;
}
