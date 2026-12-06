import { isTeamName } from "@/lib/backends";
import { backends, json, withUser } from "@/lib/server";

export const dynamic = "force-dynamic";

const NAME = /^[A-Za-z0-9._-]{1,128}$/;
type Context = { params: Promise<{ name: string }> };

function artifactRoute(method: "GET" | "DELETE") {
  return (request: Request, { params }: Context) =>
    withUser(request, async (user) => {
      const { name } = await params;
      if (!NAME.test(name)) return json({ error: "not_found", message: "No such artifact." }, 404);
      // A team artifact (DEC-0030): read for a member of the team only, which user_agent_mcp decides; never deleted.
      const team = new URL(request.url).searchParams.get("team");
      if (team !== null && !isTeamName(team)) return json({ error: "not_found", message: "No such artifact." }, 404);
      if (team !== null && method === "DELETE") {
        return json({ error: "not_allowed", message: "A team artifact cannot be deleted." }, 403);
      }
      const query = team === null ? "" : `?team=${encodeURIComponent(team)}`;
      const path = `/api/artifacts/${encodeURIComponent(name)}${query}`;
      const { status, body } = await backends().mcp.call(user, method, path);
      return status === 204 ? new Response(null, { status }) : json(body, status);
    });
}

export const GET = artifactRoute("GET");
export const DELETE = artifactRoute("DELETE");
