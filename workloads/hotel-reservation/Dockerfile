# DeathStarBench Hotel Reservation services, built from a pinned upstream
# commit. One image holds all ten service binaries; each Deployment in
# app.yaml starts one of them. Upstream's published image is only tagged
# "latest" and lags its own source (it has no review or attractions service).
FROM golang:1.21.13-bookworm AS build
ARG DSB_COMMIT=6ecb09706140f8730b5385c08f1386c654c3c526
WORKDIR /src
RUN curl -fsSL "https://codeload.github.com/delimitrou/DeathStarBench/tar.gz/${DSB_COMMIT}" \
      | tar xz --strip-components=2 "DeathStarBench-${DSB_COMMIT}/hotelReservation"
RUN CGO_ENABLED=0 GOOS=linux go install -mod=vendor -ldflags="-s -w" ./cmd/... \
    && mkdir -p /out/bin && cp /go/bin/* /out/bin/ && cp config.json /out/

FROM debian:bookworm-slim
COPY --from=build /out/ /app/
WORKDIR /app
ENV PATH=/app/bin:$PATH
USER 65534:65534
