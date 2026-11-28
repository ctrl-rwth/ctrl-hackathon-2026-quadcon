FROM node:22-bookworm-slim AS frontend
WORKDIR /src/leitstand/frontend
COPY leitstand/frontend/package*.json ./
RUN npm ci
COPY leitstand/frontend/ ./
RUN npm run build

FROM gradle:8.14.3-jdk21 AS backend
WORKDIR /src
COPY --chown=gradle:gradle protocol/ protocol/
COPY --chown=gradle:gradle leitstand/backend/ leitstand/backend/
COPY --chown=gradle:gradle leitstand/api/ leitstand/api/
COPY --from=frontend --chown=gradle:gradle /src/leitstand/frontend/dist/ leitstand/frontend/dist/
RUN gradle -p leitstand/backend --no-daemon bootJar

FROM eclipse-temurin:21-jre-jammy
WORKDIR /app
RUN mkdir -p /app/data && chown 10001:10001 /app/data
COPY --from=backend /src/leitstand/backend/build/libs/leitstand.jar /app/leitstand.jar
USER 10001:10001
EXPOSE 8090
ENTRYPOINT ["java", "-Djava.awt.headless=true", "-jar", "/app/leitstand.jar"]
