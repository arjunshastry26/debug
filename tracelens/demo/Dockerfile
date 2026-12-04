FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY demo/requirements.txt demo/requirements.txt
RUN pip install --no-cache-dir -r demo/requirements.txt

COPY sdk/ sdk/
COPY demo/ demo/
RUN pip install --no-cache-dir ./sdk

ENTRYPOINT ["python", "demo/agent.py"]
CMD ["--scenario", "all"]
