FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY settlement_agent ./settlement_agent

ENV PYTHONUNBUFFERED=1
ENV HOST=0.0.0.0
ENV PORT=8000

# Fail during image build for syntax/import errors instead of at runtime.
RUN python -m compileall -q settlement_agent

EXPOSE 8000

CMD ["python", "-m", "settlement_agent.mcp_http"]
