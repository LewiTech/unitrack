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

# A playbook rendszergazdai jogot ker (/etc/sysctl.d, /etc/modules-load.d,
# /etc/hosts). Az ansible `sudo -n`-nel hiv, ami jelszo nelkul csak ervenyes
# sudo-idobelyeggel sikerul; e nelkul a futas nem feladat-hibaval, hanem
# kapcsolati hibaval all le:
#     Premature end of stream waiting for become success
#     sudo: a password is required
# Ezt a `failed_when: false` sem tudja elnyelni, ezert itt ellenorizzuk.
BECOME_ARGS=()
if ! sudo -n true 2>/dev/null; then
  # A `sudo -v` itt NEM eleg: az ansible sajat munkamenetben hiv `sudo -n`-t,
  # es a sudoers `tty_tickets` beallitasa mellett a mi terminalunk idobelyege
  # arra nem ervenyes. A `--ask-become-pass` sem jo, mert a playbook kimeneтet
  # valtozoba gyujtjuk, igy a kerdes nem latszana. Ezert egyszer itt kerjuk be,
  # es fajlon at adjuk tovabb - a fajl 0600, es a trap torli.
  PWFILE=$(mktemp)
  chmod 600 "$PWFILE"
  trap 'rm -f "$PWFILE"' EXIT INT TERM
  printf 'A playbook rendszergazdai jogot ker (/etc/sysctl.d, /etc/hosts).\n'
  printf 'sudo jelszo: '
  IFS= read -rs SUDO_PW
  printf '\n'
  printf '%s\n' "$SUDO_PW" > "$PWFILE"
  unset SUDO_PW
  BECOME_ARGS=(--become-password-file "$PWFILE")
fi

mkdir -p docs/evidence
cd infra/ansible

# A kimenetet valtozoba gyujtjuk (a changed= szam kesobb kell), de a
# kilepesi kodot KULON kezeljuk. Korabban itt `| tail -30` allt egy
# parancsbehelyettesitesben: ha az ansible hibaval lepett ki, a `set -e`
# megallitotta a szkriptet, a hibauzenet viszont a valtozoban maradt es
# SOHA nem jelent meg. Egy nemán meghalo ellenorzes rosszabb, mint semmi.
run_playbook() {
  local out rc
  set +e
  out=$(ansible-playbook -i inventory/local.yml site.yml \
    "${BECOME_ARGS[@]+"${BECOME_ARGS[@]}"}" 2>&1)
  rc=$?
  set -e
  printf '%s' "$out"
  return $rc
}

echo "1/2  Elso futas"
if ! FIRST=$(run_playbook); then
  printf '%s\n' "$FIRST" | tail -40 >&2
  echo >&2
  echo "HIBA: az elso playbook-futas hibaval allt le (a kimenete fent)." >&2
  echo "  Gyakori ok: a playbook rendszergazdai jogot ker. Probald igy:" >&2
  echo "    cd infra/ansible && ansible-playbook -i inventory/local.yml site.yml --ask-become-pass" >&2
  exit 1
fi
echo "$FIRST" | tail -5

echo
echo "2/2  Masodik futas (itt kell a changed=0)"
if ! SECOND=$(run_playbook); then
  printf '%s\n' "$SECOND" | tail -40 >&2
  echo >&2
  echo "HIBA: a masodik playbook-futas hibaval allt le (a kimenete fent)." >&2
  exit 1
fi
echo "$SECOND" | tail -5

extract_changed() {
  # `|| true`: ha az ansible kimenete nem tartalmaz `changed=`-t, a grep
  # 1-et adna, es a `set -e` itt megallitana a szkriptet.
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
