FROM caddy:2-alpine AS proxy
FROM python:3.12-slim
WORKDIR /app
COPY --from=proxy /usr/bin/caddy /usr/local/bin/caddy
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py sim.py difficulty.py bootstrap.py verified_replays.json Caddyfile start.sh ./
COPY .streamlit/config.toml .streamlit/config.toml
CMD ["bash", "start.sh"]
