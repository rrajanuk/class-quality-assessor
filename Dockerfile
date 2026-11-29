# Runs anywhere (VPS behind a reverse proxy, or a Hugging Face Docker Space): docker build -t cqa . && docker run -p 8501:8501 cqa
FROM python:3.11-slim

RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR $HOME/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Fetch the speech model at build time so the first assessment does not wait for it.
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8')"

# The model is in the image now: at run time, load it from there and never go to the network for it.
ENV HF_HUB_OFFLINE=1

# Includes src/assets (face-detection model). data/, work/ and .env are excluded by .dockerignore.
COPY --chown=user . .
RUN mkdir -p work

EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s   CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"
# CORS and XSRF stay at Streamlit's defaults (on): behind Caddy the page, uploads and websocket share one origin.
# Hugging Face Spaces (iframe) needed them off; if you deploy there again, add the two flags back.
CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
