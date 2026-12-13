#!/usr/bin/env bash
# Az Ansible idempotenciajanak bizonyitasa.
#
# A playbook ketszer fut; a MASODIK futasban a `changed` szamnak nullanak kell
# lennie. Ez nem veletlen tulajdonsag, hanem kovetelmeny: egy nem idempotens
# konfiguraciokezeles minden futasnal mas allapotot hagy maga utan.
set -euo pipefail
cd "$(dirname "$0")/.."

EVIDENCE="docs/evidence/idempotency.md"
command -v ansible-playbook >/dev/null 2>&1 || {
  echo "HIBA: az ansible-playbook nincs telepitve." >&2
  exit 1
}

mkdir -p docs/evidence
cd infra/ansible

run_playbook() {
  ansible-playbook -i inventory/local.yml site.yml 2>&1 | tail -30
}

echo "1/2  Elso futas"
FIRST=$(run_playbook)
echo "$FIRST" | tail -5

echo
echo "2/2  Masodik futas (itt kell a changed=0)"
SECOND=$(run_playbook)
echo "$SECOND" | tail -5

extract_changed() {
  { printf '%s' "$1" | grep -oE 'changed=[0-9]+' || true; } | head -1 | cut -d= -f2
}
FIRST_CHANGED=$(extract_changed "$FIRST")
SECOND_CHANGED=$(extract_changed "$SECOND")

cd ../..
{
  echo "# Ansible idempotencia"
  echo
  echo "> **Generált bizonyíték.** Ezt a fájlt a \`scripts/idempotency-check.sh\` írta."
  echo "> Újrajátszás: \`make idempotency-check\`"
  echo
  echo "| | |"
  echo "|---|---|"
  echo "| Futtatás ideje | $(date -u +'%Y-%m-%d %H:%M:%S UTC') |"
  echo "| Első futás | \`changed=${FIRST_CHANGED:-?}\` |"
  echo "| Második futás | \`changed=${SECOND_CHANGED:-?}\` |"
  echo "| Eredmény | $([ "${SECOND_CHANGED:-1}" = "0" ] && echo 'idempotens' || echo 'NEM idempotens') |"
  echo
  echo "## Második futás kimenete"
  echo
  echo '```'
  printf '%s' "$SECOND" | tail -25
  echo '```'
  echo
  echo "## Amit ez bizonyít"
  echo
  echo "A konfigurációkezelés **újrafuttatható**: a második futás nem változtat"
  echo "semmit. Enélkül nem lehetne megmondani, hogy a gép a kívánt állapotban"
  echo "van-e, vagy csak a legutóbbi futás véletlenül így hagyta."
} > "$EVIDENCE"

echo
echo "A bizonyitek kiirva: $EVIDENCE"
if [ "${SECOND_CHANGED:-1}" = "0" ]; then
  echo "IDEMPOTENS: a masodik futas nem valtoztatott semmit."
else
  echo "NEM IDEMPOTENS: a masodik futasban changed=${SECOND_CHANGED}." >&2
  exit 1
fi
