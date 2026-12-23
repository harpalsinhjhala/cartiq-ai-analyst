# One image for both the API and the UI; docker-compose.yml picks the command.
# No Spark or Java inside: the app reads the committed Gold snapshot.
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

RUN useradd --create-home cartiq && chown cartiq /app
USER cartiq
ENV PATH=/home/cartiq/.local/bin:$PATH

COPY --chown=cartiq pyproject.toml README.md ./
COPY --chown=cartiq src ./src
RUN pip install --user --no-cache-dir -e .

# Download the 80 MB embedding model at build time, so the first question is not slow.
RUN python -c "from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2; ONNXMiniLM_L6_V2()(['warm up'])"

COPY --chown=cartiq semantic ./semantic
COPY --chown=cartiq docs/business_glossary.md ./docs/business_glossary.md
COPY --chown=cartiq data/gold_snapshot ./data/gold_snapshot
COPY --chown=cartiq .streamlit ./.streamlit

# Must exist and belong to the app user, or the logs volume is mounted as root.
RUN mkdir logs

EXPOSE 8000 8501
CMD ["uvicorn", "cartiq.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
