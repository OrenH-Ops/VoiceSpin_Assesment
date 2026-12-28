FROM golang:1.27-alpine AS build
WORKDIR /src
COPY go.mod *.go ./
# Static binary: the runtime image has no libc.
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /call-events .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /call-events /call-events
# Numeric, so Kubernetes can verify runAsNonRoot. OpenShift replaces it with a
# random UID from the project's range; the binary is readable by any user.
USER 65532
EXPOSE 8080
ENTRYPOINT ["/call-events"]
