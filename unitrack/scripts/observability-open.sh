#!/usr/bin/env bash
# A megfigyelhetosegi feluletek megnyitasa.
set -euo pipefail
echo "A megfigyelhetosegi feluletek:"
echo
printf '  %-16s %s\n' "Grafana" "http://grafana.localhost:8080"
printf '  %-16s %s\n' "Prometheus" "http://prometheus.localhost:8080"
printf '  %-16s %s\n' "Alertmanager" "http://alertmanager.localhost:8080"
printf '  %-16s %s\n' "Argo CD" "http://argocd.localhost:8080"
echo
echo "A Grafana admin jelszava:"
echo "  kubectl -n observability get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d"
echo
echo "Az Argo CD admin jelszava:"
echo "  kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d"
echo
echo "Ha a hostnevek nem oldodnak fel, futtasd: ansible-playbook -i infra/ansible/inventory/local.yml infra/ansible/site.yml --tags common"
