# Frontier Scaler Cluster

CS411 Fall 2026, Project 3. This repo has three parts that I built over the last few weeks of class:

- **recover/**: a small API that runs as 3 Pods behind a Service. It's used for the Milestone 1 recovery test.
- **gateway/ + worker/ + k8s/**: the Project 3 system. A gateway rate-limits requests and forwards them to CPU-heavy workers, and an HPA scales the workers on CPU.
- **images/**: the Lab 12 image function. It turns an uploaded image into a 128×128 PNG thumbnail. It runs on its own, outside the cluster.

Everything runs locally on my Mac (Apple Silicon) with Docker Desktop and a kind cluster. The class slides use PowerShell. The commands below are the Mac (zsh) versions I actually ran.

## Architecture

```mermaid
flowchart LR
  subgraph P3["Project 3: gateway and workers"]
    C["Client<br/>tools/load.py or curl"] -->|"localhost:18081/work"| GS["gateway-service<br/>NodePort 30180"]
    GS --> GW["gateway-deployment (2 Pods)<br/>rate limit per client IP:<br/>burst 40, refill 20/s"]
    GW -->|"http://worker-service/work"| WS["worker-service<br/>ClusterIP port 80"]
    WS --> WK["worker-deployment (2 to 5 Pods)<br/>CPU-bound /work"]
    MS["metrics-server"] -.->|"CPU readings"| HPA["worker-hpa<br/>target 50% CPU"]
    HPA -.->|"sets replicas"| WK
  end
  subgraph M1["Milestone 1: recover/"]
    C2["curl / tools/recovery.py"] -->|"localhost:18080/healthz"| AS["api-service<br/>NodePort 30080"]
    AS --> AD["api-deployment (3 Pods)"]
  end
  subgraph L12["Lab 12: images/ (runs outside the cluster)"]
    U["images/upload.py"] -->|"saves original"| ST[("images/objects/<br/>frontier-media")]
    U -->|"HTTP event, port 8082"| FN["functions_framework<br/>images/main.py → handler.py"]
    FN -->|"reads uploads/...<br/>writes thumbnails/...png"| ST
  end
```

How a request moves through Project 3: `kind.yaml` maps my laptop's port 18081 to node port 30180. The gateway Service sends it to one of the 2 gateway Pods. The gateway checks the client's token bucket. If the bucket is empty it returns 429 right away. If not, it calls `http://worker-service/work`, and the worker Service picks a Ready worker Pod. The worker does about 2 million sqrt/sin operations and returns `{"result": ...}`. The HPA reads worker CPU from metrics-server and changes the worker replica count.

## Run it from a fresh cluster

Prerequisites: Git, Docker Desktop running, kind, kubectl and Python 3.12 (I installed kind and Python with `brew install kind python@3.12`). Run everything from the project root.

**1. Python environment**
```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python tools/preflight.py        # expect HOST_PREFLIGHT_OK
source .venv/bin/activate
```

**2. Cluster and namespace**
```sh
kind create cluster --name frontier-studio --config kind.yaml
kubectl config use-context kind-frontier-studio
kubectl get nodes                          # expect Ready
kubectl apply -f namespace.yaml
```

**3. Milestone 1 API (recover/)**
```sh
docker build -t frontier-recover:studio recover
kind load docker-image frontier-recover:studio --name frontier-studio
python tools/check_manifests.py recover    # expect MANIFEST_STRUCTURE_OK
kubectl -n frontier-studio apply -f recover/
kubectl -n frontier-studio rollout status deployment/api-deployment --timeout=120s
curl -fsS http://127.0.0.1:18080/healthz    # expect APP_READY
```

**4. Gateway and worker**
```sh
python tools/check_manifests.py cluster    # expect MANIFEST_STRUCTURE_OK
docker build -t frontier-gateway:studio gateway
docker build -t frontier-worker:studio worker
kind load docker-image frontier-gateway:studio --name frontier-studio
kind load docker-image frontier-worker:studio --name frontier-studio
kubectl -n frontier-studio apply -f k8s/
kubectl -n frontier-studio rollout status deploy/gateway-deployment --timeout=120s
kubectl -n frontier-studio rollout status deploy/worker-deployment --timeout=120s
curl -i http://localhost:18081/work         # expect HTTP/1.1 200 OK and {"result":...}
```

**5. Metrics**
```sh
python tools/setup_metrics.py
kubectl -n frontier-studio top pods         # wait for numbers, not <unknown>
kubectl -n frontier-studio get hpa
```
Note: `setup_metrics.py` installs metrics-server v0.9.1 with `--kubelet-insecure-tls`. kind's kubelets use self-signed certificates, so metrics-server can't verify them without this flag. That's fine for a local cluster but not something to use in production.

## Tests

**Scaling trace (Terminal A).** Logs CPU, desired workers and Ready workers every 15 s for 12 minutes:
```sh
for i in {1..48}; do
  t=$(date +%H:%M:%S)
  cpu=$(kubectl -n frontier-studio get hpa worker-hpa -o jsonpath='{.status.currentMetrics[0].resource.current.averageUtilization}')
  desired=$(kubectl -n frontier-studio get deploy worker-deployment -o jsonpath='{.spec.replicas}')
  ready=$(kubectl -n frontier-studio get deploy worker-deployment -o jsonpath='{.status.readyReplicas}')
  echo "$t cpu=${cpu}%/50% desired=$desired ready=$ready"
  sleep 15
done | tee evidence/scaling-trace.txt
```

**Load (Terminal B)**, started after about a minute of baseline:
```sh
python tools/load.py http://localhost:18081/work --seconds 60 --clients 4 --interval 0.2 | tee evidence/load-run2.json
{ date; kubectl -n frontier-studio top pods -l app=worker; } | tee evidence/top-pods-load.txt   # about 30 s into the load
```

**Worker replacement.** Background traffic in Terminal B, recovery in Terminal A:
```sh
python tools/load.py http://localhost:18081/work --seconds 90 --clients 2 --interval 0.4 | tee evidence/load-during-recovery.json
```
```sh
python tools/recovery.py --inject --app worker
cp evidence/recovery.json evidence/recovery-worker.json
cp evidence/requests.csv evidence/requests-worker.csv
git checkout evidence/recovery.json evidence/requests.csv   # put the Milestone 1 files back
{ date; curl -i -sS http://localhost:18081/work; echo; } | tee evidence/after-recovery.txt
```

**Rate limit.** Run this after the workers are back to 2, so it doesn't affect the recovery test:
```sh
{ date; python tools/load.py http://localhost:18081/work --seconds 10 --clients 20 --interval 0; } | tee evidence/ratelimit.txt
{ date; curl -i -sS http://localhost:18081/work; echo; } | tee evidence/after-ratelimit.txt
```

**Image function (Lab 12).** Terminal A:
```sh
python -m functions_framework --source images/main.py --target scale_http --host 127.0.0.1 --port 8082
```
Terminal B:
```sh
python images/test_handler.py > evidence/image-tests.txt 2>&1
python images/make_sample.py
python images/upload.py images/sample.png --key uploads/sample.png | tee evidence/image-upload.txt
python images/verify_local.py | tee evidence/image-verify.txt
```

## Settings and why

| Setting | Value | Reason |
|---|---|---|
| Worker CPU request | 100m | This is what the HPA percentage is measured against. Idle workers use about 1m, so the baseline sits near 1%. |
| Worker CPU limit | 500m | Caps one worker so a busy Pod can't take the whole node. The busiest worker I saw under load used 205m, well under the limit. |
| Worker memory | 64Mi request, 128Mi limit | Workers used 4–16Mi in every reading, so there's plenty of headroom. |
| HPA min replicas | 2 | With 2 workers, one can be deleted while the other keeps serving. My replacement test had 0 failed requests. |
| HPA max replicas | 5 | 5 × 500m = 2.5 CPUs, which fits inside what Docker Desktop has on my Mac (8 CPUs, about 3.8 GiB) and leaves room for the gateway, API and control plane. Under load it hit the max of 5, and CPU was still at 81% at 5 workers before the load ended. So a higher max might have scaled a little further, but I kept 5 to stay safely inside my laptop's resources. |
| HPA CPU target | 50% | My baseline was 1% and sustained load hit 139%, so 50% separates the two cleanly. It's also the workshop's starting value. |
| Gateway | 2 replicas, 50m/32Mi requests, 200m/64Mi limits | I kept the starter values. The gateway only forwards requests and used about 1m CPU and 4–12Mi memory. |
| Worker and gateway probes | `/healthz`, readiness delay 3 s every 5 s, liveness delay 5 s every 10 s | Both Go apps start almost instantly. Replacement workers were Ready within 7 s. |
| API probes (recover/) | readiness and liveness delay 8 s, every 2 s | The app waits 6 s before opening its port, so the first check waits 8 s. |
| Rate limiter | burst 40, refill 20/s per client IP | I kept the starter values. My burst test shows it limits a flood while normal requests still get through. |

## Results

### Baseline and load (Dec 11, 18:54–19:07 CST)

Before load: `/work` returned HTTP 200, and workers used 1m CPU each ([top-pods.txt](evidence/top-pods.txt), [work-request.txt](evidence/work-request.txt)).

60 s load, 4 clients, 0.2 s interval: **1,070 accepted, 0 limited, 0 failed**, so about **17.8 accepted requests per second**. My earlier Dec 3 run with the same settings had 1,067 accepted, so the results are consistent ([load-run2.json](evidence/load-run2.json), [load.json](evidence/load.json)).

| Time | Checkpoint | CPU / target | Desired | Ready |
|---|---|---|---|---|
| 18:54:49 | Baseline | 1% / 50% | 2 | 2 |
| 18:56:05 | Load starts | 51% / 50% | 2 | 2 |
| 18:56:21 | Scale-up | 139% / 50% | 4 | 4 |
| 18:56:37 | At max | 123% / 50% | 5 | 5 |
| 18:57:23 | Load over | 4% / 50% | 5 | 5 |
| 19:01:46 | Scale-down starts | 1% / 50% | 4 | 4 |
| 19:02:02 | Back to baseline | 1% / 50% | 2 | 2 |

Full trace: [scaling-trace.txt](evidence/scaling-trace.txt). Scale-down waited about 5 minutes after the load ended. That's the HPA's default 300 s scale-down stabilization window. Desired and Ready matched at every 15 s check, which means new workers went Ready in under 15 s. A gap between desired and Ready probably existed for a few seconds but was shorter than my sampling interval. During load the CPU was uneven between workers: one used 205m while a brand new one used 1m ([top-pods-load.txt](evidence/top-pods-load.txt)). Existing connections stay on the Pods they started on, so new workers take a little while to pick up traffic.

The Dec 3 run shows the same pattern: 2 → 4 → 5 workers, then back to 2 about 5 minutes after load ([hpa-watch.txt](evidence/hpa-watch.txt), [baseline.txt](evidence/baseline.txt)).

### Rate limit (Dec 11, 19:12 CST)

10 s burst, 20 clients, no delay: **478 accepted (200), 7,069 limited (429), 0 unexpected failures** ([ratelimit.txt](evidence/ratelimit.txt)). That's about 755 requests per second offered and 47.8 per second accepted.

This matches the limiter's math. Each gateway Pod gives a client 40 requests up front plus 20 per second, so 40 + 20 × 10 = 240 per gateway. I have 2 gateways, so about 480 total. The limiter is per gateway process and not shared between replicas, so adding gateways raises a client's effective limit. All my test traffic came from the same local address, so it shared one bucket per gateway.

Right after the burst, a normal request got **HTTP 200** ([after-ratelimit.txt](evidence/after-ratelimit.txt)). The flood gets 429s, but a client sending at a normal rate is still served because its bucket refills quickly.

### Worker replacement (Dec 11, 19:10 CST)

`tools/recovery.py --inject --app worker` deleted `worker-deployment-7bdf77cd49-2kwzp` while traffic kept running ([recovery-worker.json](evidence/recovery-worker.json), [requests-worker.csv](evidence/requests-worker.csv)):

- Before UIDs: `5dce5ba3-a2e1-42c0-bbd1-516456d6df4d`, `799e10cc-becf-46b7-8258-a09a7575d027`
- After UIDs: `5dce5ba3-a2e1-42c0-bbd1-516456d6df4d`, `cea09021-c31b-4fff-80cb-aa1dc0c54242` (the new Pod)
- Back to 2 Ready workers in **6.97 s**, with SELF_HEALED
- Sampled requests: 41, with 0 failed
- Background load during the test: 418 accepted, 0 limited, 0 failed ([load-during-recovery.json](evidence/load-during-recovery.json))
- After recovery, `/work` returned HTTP 200 ([after-recovery.txt](evidence/after-recovery.txt))

This shows one Pod being replaced while the other worker keeps serving. It doesn't prove the system survives a whole node failing. kind runs one node here, so a node failure would take everything down.

### Milestone 1 API recovery (Nov 19)

3 API Pods, deleted one each run. Run 1: back in 9.39 s, 56 requests, 0 failed. Run 2: 8.79 s, 53 requests, 0 failed. Both SELF_HEALED ([recovery-first.json](evidence/recovery-first.json), [requests-first.csv](evidence/requests-first.csv), [recovery.json](evidence/recovery.json), [requests.csv](evidence/requests.csv)).

### Image function (Lab 12)

- Logic tests: 7 passed, IMAGE_LOGIC_OK ([image-tests.txt](evidence/image-tests.txt), [images/test-output.txt](images/test-output.txt)). These use mocked storage.
- HTTP run: upload `uploads/sample.png` → `thumbnails/uploads/sample.png.png`, SCALE_OK ([image-upload.txt](evidence/image-upload.txt))
- `verify_local.py`: real file 128×102, duplicate event wrote the same key with the same bytes, invalid image got 422 with no thumbnail ([image-verify.txt](evidence/image-verify.txt), [images/local-function.json](images/local-function.json))
- Source and thumbnail pair: [image-source.png](evidence/image-source.png) (500×400) → [image-thumbnail.png](evidence/image-thumbnail.png) (128×102)

## Individual Cloud Phase Gate

- **Deployment run:** On Dec 11 I rebuilt both images, loaded them into kind, applied `k8s/` and waited for both rollouts. `/work` returned HTTP 200 with a JSON result.
- **Load observation:** My 60 second test pushed worker CPU to 139% of the 50% target. The HPA went from 2 to 5 workers in roughly 30 seconds. It came back to 2 about 5 minutes after the load stopped.
- **Health signal:** I watched each worker's READY column and the HPA's CPU reading. After I deleted a worker, the new Pod had a new UID and showed 1/1 Ready in under 7 seconds with no failed requests.
- **Setting I chose:** I set the minimum to 2 workers. With only 1, deleting it would leave nothing to serve requests. With 2, the replacement test had 0 failures.

## Evidence index

| File | What it shows |
|---|---|
| [versions.txt](evidence/versions.txt) | Commit, kind, kubectl, server and Docker versions for the Dec 11 run |
| [work-request.txt](evidence/work-request.txt) | `/work` returns HTTP 200 |
| [top-pods.txt](evidence/top-pods.txt) | Baseline CPU and memory for all Pods |
| [scaling-trace.txt](evidence/scaling-trace.txt) | CPU, desired and Ready every 15 s through scale-up and scale-down |
| [load-run2.json](evidence/load-run2.json) | 60 s load totals (Dec 11) |
| [top-pods-load.txt](evidence/top-pods-load.txt) | Worker CPU during load |
| [ratelimit.txt](evidence/ratelimit.txt) / [after-ratelimit.txt](evidence/after-ratelimit.txt) | Burst counts and a normal request afterward |
| [recovery-worker.json](evidence/recovery-worker.json) / [requests-worker.csv](evidence/requests-worker.csv) | Worker replacement trace |
| [load-during-recovery.json](evidence/load-during-recovery.json) / [after-recovery.txt](evidence/after-recovery.txt) | Traffic during and after the replacement |
| [baseline.txt](evidence/baseline.txt) / [load.json](evidence/load.json) / [hpa-watch.txt](evidence/hpa-watch.txt) | First scaling run (Dec 3) |
| [recovery-first.json](evidence/recovery-first.json) / [recovery.json](evidence/recovery.json) | Milestone 1 API recovery runs |
| [image-tests.txt](evidence/image-tests.txt) / [image-upload.txt](evidence/image-upload.txt) / [image-verify.txt](evidence/image-verify.txt) | Lab 12 tests and HTTP run |

## Notes and what changed

- The slides use PowerShell. I'm on a Mac, so I used zsh versions of each command (`source .venv/bin/activate`, `curl` instead of `curl.exe`, `cat`/`cp` instead of `Get-Content`/`Copy-Item`).
- I chose HPA bounds of 2–5 instead of the workshop's 1–4, for the reasons in the settings table.
- I added `og-images/` (my backup of the original image starter files) and the `Claude outputs/` folder to `.gitignore` and removed them from the repo.
- When Docker Desktop restarts, all Pods show a restart count. That's expected and they come back Ready on their own.
- Final verification on Dec 11: I rebuilt, redeployed and reran the load, scaling, rate-limit, worker replacement and image tests from commit `d7b8fe0`. All of them passed with 0 unexpected failures. The final commit only adds this README, the evidence files and the updated `images/make_sample.py` from Blackboard. No service code or manifests changed.
