# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 optimizer
USER optimizer

ENTRYPOINT ["eks-cost-optimizer"]
CMD ["--help"]
