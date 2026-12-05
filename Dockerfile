# Lemory — self-hosted local memory middleware.
#
#   docker build -t lemory .
#   docker run -p 127.0.0.1:8377:8377 -v /path/to/vault:/vault -v lemory-models:/home/lemory/.cache lemory
#
# Keyless by default (Korean-tuned e5 ONNX embeddings download once into the
# models volume). Pass -e ANTHROPIC_API_KEY=... (or GEMINI_API_KEY) for cloud
# answers. The container binds 0.0.0.0 internally; publish the port to
# localhost only (-p 127.0.0.1:8377:8377) OR set LEMORY_API_TOKEN and expose
# it — remote clients without the Bearer token are refused by design.
# Runs as an unprivileged user (uid 10001); the vault volume must be writable
# by it (e.g. `--user $(id -u):$(id -g)` for a bind-mounted host folder).
FROM python:3.13-slim

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin lemory

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[mcp]"

RUN mkdir -p /vault /home/lemory/.cache && chown -R lemory:lemory /vault /home/lemory
USER lemory
ENV HOME=/home/lemory LEMORY_VAULT=/vault PYTHONUTF8=1

VOLUME /vault
EXPOSE 8377
CMD ["lemory", "serve", "--host", "0.0.0.0", "--port", "8377"]
