import { isTeamName } from "@/lib/backends";
import { backends, json, withUser } from "@/lib/server";

export const dynamic = "force-dynamic";

// Who the user is and what they may use, as user_agent_mcp sees them; with `?team=payments`, what they may use in
// that team's scope (user_agent_mcp intersects the grants, and refuses a team the user is not in).
export const GET = (request: Request) =>
  withUser(request, async (user) => {
    const team = new URL(request.url).searchParams.get("team") ?? undefined;
    if (team !== undefined && !isTeamName(team)) return json({ error: "invalid", message: "Not a team." }, 400);
    const { status, body } = await backends().mcp.call(user, "GET", "/api/me", undefined, team);
    return json(body, status);
  });
