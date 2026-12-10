# eclipse-temurin:21-jre, pinned by multi-arch index digest (has linux/arm64).
FROM eclipse-temurin:21-jre@sha256:d77e090ae1f6970c047b443c6f0a6c1358b0426d44432bb5a7753408cd43de0d
RUN useradd --system --uid 10001 scorer \
    && mkdir -p /var/lib/railguard/streams && chown scorer /var/lib/railguard/streams
WORKDIR /app
COPY build/libs/scorer.jar /app/scorer.jar
USER scorer
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=25"
# glibc keeps freed RocksDB memory in per-thread arenas; two arenas stop it piling up.
ENV MALLOC_ARENA_MAX=2
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/scorer.jar"]
