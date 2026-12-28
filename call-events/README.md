# VoiceSpin DevOps assessment

`call-events`: a small Go service that counts call events in memory, a Python script that
summarizes event files, and the files to ship the service to OpenShift with
GitLab CI/CD.

| Path | Content |
|---|---|
| `service/` | Go service, tests, Dockerfile |
| `automation/` | `summary.py`, tests, sample file |
| `deploy/` | OpenShift Deployment, Service, Route |
| `deploy/setup/` | Pipeline account, applied once by an admin |
| `deploy/test/` | Deployment test, run by `.github/workflows/deploy-test.yml` |
| `.gitlab-ci.yml` | Test → Build → Deploy pipeline |

## Run and test locally

Requires Go 1.27+ and Python 3.10+. No third-party packages.
Run each block from this folder.

```bash
# Service, on http://localhost:8080
cd service
go test ./...          # add -race to detect unsafe concurrent access (needs gcc)
go run .
```

```bash
curl -i -d '{"session_id":"call-123","event_type":"call.started"}' localhost:8080/events   # 202
curl -i -d '{bad json' localhost:8080/events                                               # 400
curl localhost:8080/stats                                                                  # {"call.started":1}
curl localhost:8080/healthz                                                                # {"status":"ok"}
```

```bash
# Script
cd automation
python3 -m unittest
python3 summary.py sample.jsonl
```

```bash
# Container, with restrictions similar to OpenShift's
docker build -t call-events service
docker run --rm -p 8080:8080 --user 1000680000:0 --cap-drop ALL --read-only call-events
```

An event is valid when it is a JSON object whose `session_id` and `event_type`
are non-empty strings, with `event_type` up to 128 bytes. The service and the
script apply the same rules. The script ignores blank lines, and exits with
code 1 if the file cannot be read.

| Endpoint | Response |
|---|---|
| `POST /events` | 202 accepted, 400 invalid event, 503 when a new type would exceed the limit of 1000 distinct types |
| `GET /stats` | 200 with the number of events per type |
| `GET /healthz` | 200 while the process is serving |

## Deployment

One-time setup of the OpenShift project:

```bash
# Lets the cluster pull from the GitLab registry (deploy token with read_registry).
# The token is read from a prompt, so it stays out of the shell history.
read -rsp 'Registry token: ' REGISTRY_TOKEN
oc create secret docker-registry gitlab-registry \
  --docker-server=<registry> --docker-username=<user> --docker-password="$REGISTRY_TOKEN"
unset REGISTRY_TOKEN

# Account used by the pipeline, limited to the resources in deploy/
oc apply -f deploy/setup/deployer.yaml
oc create token gitlab-deployer --duration=720h
```

Use a separate OpenShift project for this app: an account that can create
Deployments can run pods that use any Secret of the same project.

In GitLab, under Settings > CI/CD > General pipelines, set the CI/CD
configuration file to `call-events/.gitlab-ci.yml`. By default GitLab looks for
it only in the repository root.

CI/CD variables to define in GitLab: `OPENSHIFT_SERVER`, `OPENSHIFT_NAMESPACE`
and `OPENSHIFT_TOKEN` (masked and protected). GitLab provides the registry
credentials itself. The build job needs a runner that allows Docker-in-Docker.

Images are tagged with the full commit SHA. The production deploy is a manual
job that exists only on the default branch.

### Verify

```bash
oc rollout status deployment/call-events
oc get pods -l app=call-events                  # 2 pods, READY 1/1
oc get endpointslices -l kubernetes.io/service-name=call-events
curl -i https://$(oc get route call-events -o jsonpath='{.spec.host}')/healthz
```

### Troubleshoot

`maxUnavailable: 0` keeps the old pods serving while a new release fails. Start
with `oc get pods` and `oc get events --sort-by=.lastTimestamp`, then:

| Symptom | Check | Usual cause |
|---|---|---|
| No new pods | `oc describe replicaset -l app=call-events` | SCC rejection, quota exceeded |
| `ImagePullBackOff` | `oc describe pod <pod>` | Missing `gitlab-registry` secret, wrong tag |
| `CrashLoopBackOff` | `oc logs <pod> --previous` | Error at startup; `OOMKilled` means the memory limit is too low |
| Running, not Ready | `oc describe pod <pod>` | Readiness probe failing: wrong port or path |
| Pods Ready, Route returns 503 | `oc describe route call-events`, endpoints as above | Service selector or port mismatch |

Roll back with `oc rollout undo deployment/call-events`.

### Automated deployment test

`.github/workflows/deploy-test.yml` builds the image and deploys it to a
temporary [MicroShift](https://github.com/microshift-io/microshift) cluster, a
small OpenShift, inside a GitHub runner. It checks the assigned SCC and user ID, the
endpoints through the TLS Route, a rolling update under load, and a failed
release followed by a rollback. It uses no secrets and touches no real
environment.

GitHub runs workflows only from `.github/` in the repository root, so this one
does not start from its current folder. To run it, copy it there and push. Past
runs are in the Actions tab.

## Known limitations

- **Counters are per pod.** The task asks for in-memory counters and also for
  two replicas, so `/stats` returns only the counts of the pod that answered,
  and a restart or rollout resets them. Correct totals need shared storage
  (for example Redis `HINCRBY`) or Prometheus metrics summed across pods.
- The API has no authentication or rate limit, so anyone who can reach the
  Route can add events, or fill the 1000 event types and block new ones.

## Use of AI

**Tool:** Claude Code (Claude Opus 5.6) wrote the code, tests, configuration
and this document.

**Checked by running it:**

- Go and Python tests, first against empty stubs to confirm that they fail.
- The Go tests with the race detector (50 parallel workers).
- The compiled binary with `curl`, as a random non-root UID without
  capabilities, including a clean shutdown on `SIGTERM`.
- The YAML files against the Kubernetes, OpenShift Route and GitLab CI schemas.
- The image and manifests on a temporary MicroShift cluster, as described above.

**Not checked:** the GitLab pipeline was not run, including the registry push,
the pull secret and `oc login`. Nothing was deployed to a full OpenShift cluster.

**Problems found in the AI output:**

- The first version stored any number of event types of any length. About 1,500
  requests pushed its memory over the pod limit. Both are now limited.
- The service and the script disagreed on some invalid events, for example keys
  in the wrong case. Both now apply the same strict rules.
- The script printed event types unescaped, so an event could forge lines of the
  report.
- The setup gave the pipeline the broad `edit` role. It now has a minimal one.
- The first draft pulled the `oc` image as `latest`, so a deploy could change
  without a commit. It is now pinned to a version.
- The first shutdown code handled an error that `Shutdown` never returns. The
  dead check was removed.
- Following the task literally gives per-pod counters, described above. Unit tests
  do not reveal this, because they run a single instance.
