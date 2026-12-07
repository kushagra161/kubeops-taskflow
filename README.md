# KubeOps TaskFlow — Cloud-Native Microservices on Kubernetes


![kubeops](docs/1_kubeops.png)
![kubeops_pipeline](docs/5_kubeops_pipeline.png)

A production-style DevOps project: two Python microservices (auth + tasks) packaged as hardened Docker images, deployed to Kubernetes with autoscaling, zero-downtime rollouts, network policies and full Prometheus/Grafana observability, shipped by a GitHub Actions CI/CD pipeline with vulnerability scanning.

```
              ┌──────────── GitHub Actions ─────────────┐
 git push ──▶ │ lint+test ─▶ build ─▶ Trivy scan ─▶ GHCR │ ─▶ deploy to kind ─▶ smoke test
              └──────────────────────────────────────────┘
                                   │
      ┌────────────────────── Kubernetes (namespace: taskflow) ──────────────────────┐
      │  NGINX Ingress ──/auth──▶ auth Deployment (HPA 2-10 pods) ─┐                 │
      │                ──/tasks─▶ tasks Deployment (HPA 2-10 pods) ─┼─▶ Postgres      │
      │                                                             │   StatefulSet   │
      │  Prometheus ◀── /metrics (scrape annotations)               │   + PVC         │
      │  Grafana dashboard + alert rules     NetworkPolicy: only apps → DB           │
      └──────────────────────────────────────────────────────────────────────────────┘
```

## What it shows
| Area | Implementation |
|---|---|
| Microservices | `auth-service` issues JWTs, `task-service` validates them (stateless auth across services) |
| Containers | Multi-stage builds, non-root user, healthchecks, read-only root filesystem in K8s |
| Kubernetes | Deployments, StatefulSet + PVC, Services, Ingress, ConfigMap/Secret, Kustomize overlays |
| Reliability | Readiness/liveness probes, RollingUpdate with `maxUnavailable: 0`, PodDisruptionBudgets |
| Scaling | HorizontalPodAutoscaler on CPU (70%), resource requests/limits |
| Security | NetworkPolicy, `runAsNonRoot`, no privilege escalation, Trivy image scan blocks CRITICAL CVEs |
| Observability | Prometheus metrics (RPS, latency histograms, errors), Grafana "golden signals" dashboard, SLO alert rules |
| CI/CD | Lint → test → build → scan → push to GHCR → deploy to ephemeral kind cluster → smoke test |

## Run locally (Docker Compose)
```bash
docker compose up --build
# Grafana: http://localhost:3000 (admin/admin) | Prometheus: http://localhost:9090
curl -X POST localhost:5001/auth/signup -H "Content-Type: application/json" -d '{"email":"me@x.com","password":"password123"}'
TOKEN=$(curl -s -X POST localhost:5001/auth/login -H "Content-Type: application/json" -d '{"email":"me@x.com","password":"password123"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -X POST localhost:5002/tasks -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"title":"Learn K8s"}'
```

## Deploy to Kubernetes (minikube / kind / EKS)
```bash
minikube start && minikube addons enable ingress metrics-server
eval $(minikube docker-env)
docker build -t ghcr.io/kushagra161/taskflow-auth-service:latest services/auth-service
docker build -t ghcr.io/kushagra161/taskflow-task-service:latest services/task-service
kubectl apply -k k8s/overlays/prod
kubectl -n taskflow get pods,hpa
# Load test to watch autoscaling:
kubectl -n taskflow run load --rm -it --image=busybox -- sh -c "while true; do wget -q -O- http://tasks/healthz; done"
```

## Tests
```bash
pip install -r services/task-service/requirements.txt pytest
pytest -q     # signup/login, JWT across services, CRUD, tenant isolation, health checks
```

## API
| Method | Path | Service |
|---|---|---|
| POST | `/auth/signup`, `/auth/login` | auth |
| GET/POST | `/tasks` (filter `?status=done`) | tasks |
| PATCH/DELETE | `/tasks/<id>` | tasks |
| GET | `/healthz`, `/readyz`, `/metrics` | both |

## Production next steps
Move secrets to AWS Secrets Manager via External Secrets Operator, use Amazon RDS instead of in-cluster Postgres, and deploy to EKS with Argo CD (GitOps).
