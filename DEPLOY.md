# Deploying to the homelab

Production runs on the homelab Kubernetes cluster through ArgoCD (GitOps). Manifests live in
`homelab-infra/apps/scoutification/` and `homelab-infra/core/scoutification-app.yaml`.
The app source ships as ConfigMaps. An init container `pip install`s the hash-locked dependencies
at pod start, so there is no image to build or registry to push to.

| What | Where |
|---|---|
| Form + API (public) | `https://scout.thaliawebb.dev` · LAN `http://scout.192.168.0.17.nip.io` |
| Dashboard (LAN only) | `http://scout-dash.192.168.0.17.nip.io` |
| Database | `postgres` Deployment, 2 Gi `fast-ssd` PVC, dumped nightly by `db-backup` |

## First deploy

```sh
export KUBECONFIG=~/kubeconfig
cd ~/dev/projects/homelab-infra

# 1. Secret (DB password is generated; keep the scout code to hand out)
apps/scoutification/make-secret.sh '<scout-code>' '<new TBA read key>'

# 2. Commit ONLY the scoutification files, push, register the app once
git add apps/scoutification core/scoutification-app.yaml
git commit -m "scoutification: Postgres-backed scouting app"
git push
kubectl apply -f core/scoutification-app.yaml

# 3. Watch it come up (first start downloads ~500 MB of Python wheels for the dashboard)
kubectl get application scoutification -n argocd
kubectl -n scoutification get pods -w
curl -s https://scout.thaliawebb.dev/healthz
```

## Updating the app

```sh
cd <scoutification repo> && TEST_DATABASE_URL=... pytest     # tests first
deploy/sync-to-infra.sh                                      # copies source into homelab-infra
cd ~/dev/projects/homelab-infra && git add apps/scoutification && git commit -m "scoutification: <what>" && git push
```

## Before each event

1. Set `EVENT_KEY` (both Deployments in `scoutification.yaml`) to the TBA event key, commit and push.
2. Rotate the scout code: `apps/scoutification/make-secret.sh '<new code>' '<tba key>'`.
3. Open the form on a phone on mobile data and submit a test entry; delete it afterwards:
   `kubectl -n scoutification exec deploy/postgres -- psql -U scout -c "DELETE FROM match_scouting WHERE scouter_name='test'"`.

## Restore from backup

Dumps land in the Duplicati backup volume as `scoutification_postgres.sql` (a `pg_dumpall`):

```sh
kubectl -n scoutification exec -i deploy/postgres -- psql -U scout -d postgres < scoutification_postgres.sql
```

## Exposing the dashboard at events

The dashboard has no login. Create a Cloudflare Access application for `scout-dash.thaliawebb.dev`
(allow only the strategy team's emails), confirm it prompts for login, then uncomment that host in the
`scout-dashboard` Ingress.
