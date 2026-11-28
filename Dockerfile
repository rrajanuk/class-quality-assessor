# Hugging Face Space (SDK: docker). Also runs anywhere: docker build -t cqa . && docker run -p 8501:8501 cqa
FROM python:3.11-slim

RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR $HOME/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Fetch the speech model at build time so the first assessment does not wait for it.
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8')"

# Includes src/assets (face-detection model). data/, work/ and .env are excluded by .dockerignore.
COPY --chown=user . .
RUN mkdir -p work

EXPOSE 8501
# CORS/XSRF protection is off because Spaces serve the app inside an iframe; uploads fail otherwise.
CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", \
     "--server.enableCORS=false", "--server.enableXsrfProtection=false"]
