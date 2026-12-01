# wrk2 (constant request rate) from the same pinned DeathStarBench commit,
# plus the phase runner and the request mix.
FROM ubuntu:22.04 AS build
ARG DSB_COMMIT=6ecb09706140f8730b5385c08f1386c654c3c526
# wrk2/deps/luajit is a git submodule at this commit, so not in the tarball.
ARG LUAJIT_COMMIT=2090842410e0ba6f81fad310a77bf5432488249a
RUN apt-get update -y \
    && apt-get install -y --no-install-recommends build-essential ca-certificates curl libssl-dev zlib1g-dev luarocks \
    && luarocks install luasocket
WORKDIR /src
RUN curl -fsSL "https://codeload.github.com/delimitrou/DeathStarBench/tar.gz/${DSB_COMMIT}" \
      | tar xz --strip-components=2 "DeathStarBench-${DSB_COMMIT}/wrk2" \
    && curl -fsSL "https://codeload.github.com/LuaJIT/LuaJIT/tar.gz/${LUAJIT_COMMIT}" \
      | tar xz --strip-components=1 -C deps/luajit \
    && make && cp wrk /usr/local/bin/wrk

FROM ubuntu:22.04
RUN apt-get update -y \
    && apt-get install -y --no-install-recommends ca-certificates curl libssl3 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /usr/local/bin/wrk /usr/local/bin/wrk
COPY --from=build /usr/local/lib/lua /usr/local/lib/lua
COPY --from=build /usr/local/share/lua /usr/local/share/lua
COPY run.sh mixed-workload.lua /loadgen/
USER 65534:65534
ENTRYPOINT ["bash", "/loadgen/run.sh"]
CMD ["full"]
