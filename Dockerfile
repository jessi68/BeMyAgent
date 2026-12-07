FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY settlement_agent ./settlement_agent

ENV PYTHONUNBUFFERED=1
ENV HOST=0.0.0.0
ENV PORT=8000

EXPOSE 8000

CMD ["python", "-m", "settlement_agent.mcp_http"]
