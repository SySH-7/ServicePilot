FROM node:24-bookworm-slim AS client
WORKDIR /build/frontend
RUN npm install --global pnpm@11.25.0
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM python:3.13-slim AS service
WORKDIR /app/backend
RUN pip install --no-cache-dir uv==0.13.6 && useradd --create-home app
COPY backend/ ./
RUN uv sync --locked --no-dev
COPY --from=client /build/frontend/dist /app/frontend/dist
COPY --chmod=755 scripts/container-start.sh /usr/local/bin/servicepilot-start
ENV PATH="/app/backend/.venv/bin:$PATH" PILOT_FRONTEND_DIR="/app/frontend/dist"
USER app
EXPOSE 8130
ENTRYPOINT ["servicepilot-start"]
