# Build context: the repository root (uv workspace): docker build -f event_based_agents/ci_workflow_agent/Dockerfile .
# ci_workflow_agent runs on Agent Runtime (deploy.py); this image runs its main() only, which says so and exits.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.16 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY . .
RUN uv sync --frozen --no-dev --no-editable --package sdlc-ci-workflow-agent

FROM python:3.12-slim
COPY --from=build /app/.venv /app/.venv
# The skills ship with the agent, as deploy.py packages them into the engine.
COPY --from=build /app/skills /app/skills
ENV PATH=/app/.venv/bin:$PATH SDLC_SKILLS_DIR=/app/skills
USER nobody
CMD ["sdlc-ci-workflow-agent"]
