FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY settlement_agent ./settlement_agent

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "settlement_agent.mcp_server"]
