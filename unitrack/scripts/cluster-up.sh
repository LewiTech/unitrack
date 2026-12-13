#!/usr/bin/env bash
# k3d klaszter + platform egy paranccsal (OpenTofu 1. es 2. reteg).
set -euo pipefail
cd "$(dirname "$0")/.."

ENV_DIR="infra/tofu"
for tool in k3d kubectl helm tofu; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "HIBA: a '$tool' nincs telepitve. Futtasd: make tools-check" >&2
    exit 1
  }
done

# ---------------------------------------------------------------------------
#  Elozetes ellenorzes
#
#  Ket dolgot nezunk meg, mert mindketto UGYANAZZAL a hasznalhatatlan
#  tunettel jelentkezik: a klaszter latszolag letrejon, majd a szerver
#  ujrainditasi ciklusba kerul, es minden kubectl-hivas ennyit mond:
#      Unable to connect to the server: EOF
#  Az okot csak a konteneren naploja arulja el. Ezert inkabb ELORE nezzuk meg.
# ---------------------------------------------------------------------------

#  1. Kernelmodulok.
#
#  A flannel (a k3s alapertelmezett halozati retege) VXLAN-eszkozt hoz letre.
#  Ha a kernelben nincs VXLAN-tamogatas, a flannel kilep:
#      flannel exited: failed to register flannel network: operation not supported
#  es magaval viszi a k3s szervert. Kontenerbol modult betolteni nem lehet,
#  ezert ez a gazdagep feladata.
#
#  A beepitett es a betoltott modul is megjelenik a /sys/module alatt, ezert
#  azt nezzuk, nem a /proc/modules-t (ott a beepitettek nem latszanak).
#  Tobb jelzest nezunk, mert egyik sem teljes onmagaban:
#    /sys/module/<nev>  - betoltott modul; beepitettnel CSAK akkor letezik,
#                         ha a modulnak vannak parameterei (ezert onmagaban
#                         hamis riasztast ad - ez a korabbi hibam),
#    /proc/modules      - csak a betoltottek,
#    modules.builtin    - a kernelbe forditottak,
#    modinfo            - a lemezen megtalalhato, betoltheto modul.
check_module() {
  local name="$1"
  if [ -d "/sys/module/${name}" ] \
    || grep -qw "^${name}" /proc/modules 2>/dev/null \
    || grep -q "/${name}\.ko" "/lib/modules/$(uname -r)/modules.builtin" 2>/dev/null \
    || modinfo "${name}" >/dev/null 2>&1; then
    echo "  [ok] kernelmodul: ${name}"
    return 0
  fi
  echo "  NEM TALALHATO a '${name}' kernelmodul."
  echo "            sudo modprobe ${name}"
  echo "            echo ${name} | sudo tee /etc/modules-load.d/k3s.conf  # ujrainditas utan is"
  return 1
}

#  2. Szabad lemezterulet.
#
#  A kubelet "disk-pressure" taintet tesz a node-ra, ha a szabad hely a
#  kuszob ala esik, es ettol EGYETLEN pod sem utemezheto:
#      0/2 nodes are available: 2 node(s) had untolerated taint
#      {node.kubernetes.io/disk-pressure: }
#  A klaszter latszolag egeszseges - a hiba csak a podok Pending allapotan
#  latszik, az okot pedig csak a `kubectl describe pod` esemenyei mondjak meg.
#  A kuszobot a k3s_args 5%-ra viszi le; itt 7% alatt mar szolunk.
check_disk() {
  local avail_pct
  avail_pct=$(df --output=avail,size / 2>/dev/null | awk 'NR==2 {printf "%d", $1 * 100 / $2}')
  [ -n "$avail_pct" ] || return 0
  if [ "$avail_pct" -lt 7 ]; then
    echo "  FIGYELEM: a / lemezen ${avail_pct}% a szabad hely."
    echo "            A kubelet 5% alatt nem fog podot utemezni."
    echo "            Szabadits fel helyet, pl.:  sudo pacman -Scc    (Arch)"
    echo "                                        docker system prune -af"
    return 1
  fi
  echo "  [ok] szabad lemezterulet: ${avail_pct}%"
  return 0
}

#  3. inotify-korlatok. A k3s komponensei sok inotify-peldanyt hasznalnak.
#  (A korabbi verzioban itt egy konkret szam szerepelt alapertelmezesnek;
#  az teves volt, ezert csak a kuszoboket ellenorizzuk, nem talalgatunk.)
check_sysctl() {
  local key="$1" want="$2" have
  have=$(cat "/proc/sys/${key//.//}" 2>/dev/null || echo 0)
  if [ "$have" -lt "$want" ]; then
    echo "  FIGYELEM: ${key} = ${have} (ajanlott legalabb ${want})"
    echo "            sudo sysctl -w ${key}=${want}"
    return 1
  fi
  echo "  [ok] ${key} = ${have}"
  return 0
}

echo "0/5  Elofeltetelek"
LOW=0

#  A VXLAN-modul csak a flannel ALAPERTELMEZETT modjahoz kell. Ha a
#  konfiguracio mas hatteret valaszt (host-gw), a kovetelmeny nem all fenn -
#  ezert a konfiguraciobol olvassuk ki, mit kell egyaltalan ellenoriznunk.
# A `|| true` NEM dekoracio: ha nincs talalat, a grep 1-gyel ter vissza, amit
# a `pipefail` a teljes szkript hibajava tesz - vagyis a JO eset (nincs
# felulirva a flannel hattere) allitana meg a telepitest.
FLANNEL_BACKEND=$({ grep -o -- '--flannel-backend=[a-z-]*' "$ENV_DIR/variables.tf" || true; } \
  | head -1 | cut -d= -f2)
if [ -n "$FLANNEL_BACKEND" ] && [ "$FLANNEL_BACKEND" != "vxlan" ]; then
  echo "  [ok] flannel-backend=${FLANNEL_BACKEND} - VXLAN-modul nem szukseges"
else
  check_module vxlan || LOW=1
fi
check_disk || LOW=1

check_sysctl fs.inotify.max_user_instances 256 || LOW=1
check_sysctl fs.inotify.max_user_watches 131072 || LOW=1
if [ "$LOW" = "1" ]; then
  echo
  echo "  A k3s e nelkul elindul, de rovidesen ujrainditasi ciklusba kerul."
  echo "  Futtasd a fenti parancsokat (vagy az Ansible playbookot), majd ujra."
  echo
  echo "  Ha a VXLAN nem elerheto es nem akarsz modult tolteni, a flannel"
  echo "  mukodik VXLAN nelkul is - a k3d node-ok egy Docker-halozaton vannak,"
  echo "  igy eleg a sima utvonal-alapu mod. Vedd fel az infra/tofu/variables.tf"
  echo "  k3s_args listajaba:  \"--flannel-backend=host-gw@server:*\""
  echo
  echo "  Atlepes (nem ajanlott):  SKIP_SYSCTL_CHECK=1 make cluster-up"
  [ "${SKIP_SYSCTL_CHECK:-0}" = "1" ] || exit 1
fi
echo

echo "1/5  OpenTofu inicializalas"
tofu -chdir="$ENV_DIR" init -upgrade

# ---------------------------------------------------------------------------
#  KET SZAKASZBAN alkalmazunk, es ez nem kenyelmi dontes.
#
#  A `kubernetes` es a `helm` provider a kubeconfig FAJLRA van konfiguralva,
#  azt viszont ugyanez az apply hozza letre (a k3d). A provider-konfiguracio
#  mar a TERV keszitesekor kiertekelodik, amikor a fajl meg nem letezik:
#      'config_path' refers to an invalid path: .../infra/tofu/kubeconfig
#
#  Ezert eloszor csak a klasztert epitjuk fel (`-target`), es a platformot
#  csak utana - akkor a kubeconfig mar a helyen van.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
#  Az allapot es a VALOSAG osszevetese.
#
#  A `null_resource.cluster` allapota es a tenyleges klaszter kulon utakon
#  jarhat: a klasztert barmikor torolhetik a tofu megkerdezese nelkul
#  (`k3d cluster delete`), es a kubeconfig fajl is eltunhet. A tofu ilyenkor
#  "kesz"-nek latja az eroforrast, a provisioner NEM fut ujra, igy a
#  kubeconfig sosem keszul el. A kovetkezo lepes pedig nem ertheto hibat ad,
#  hanem csendben az ALAPERTELMEZETT cimre esik vissza:
#      The connection to the server localhost:8080 was refused
#      Post "http://localhost/api/v1/namespaces": dial tcp [::1]:80
#  Ezert minden futas elejen helyreallitjuk az osszhangot.
# ---------------------------------------------------------------------------
CLUSTER=$(sed -n '/variable "cluster_name"/,/^}/p' "$ENV_DIR/variables.tf" \
  | grep -m1 'default' | cut -d'"' -f2)
CLUSTER=${CLUSTER:-unitrack}
REPLACE=()

if k3d cluster list "$CLUSTER" >/dev/null 2>&1; then
  # A klaszter el. A kubeconfig barmikor eltunhetett - ujrairni olcso es
  # idempotens, igy a providerek biztosan ervenyes fajlt talalnak.
  k3d kubeconfig write "$CLUSTER" --output "$ENV_DIR/kubeconfig" >/dev/null
  chmod 600 "$ENV_DIR/kubeconfig"
  echo "  [ok] kubeconfig frissitve: $ENV_DIR/kubeconfig"
elif tofu -chdir="$ENV_DIR" state list 2>/dev/null | grep -qx 'null_resource.cluster'; then
  echo "  A '$CLUSTER' klaszter nincs meg, de az allapotban szerepel."
  echo "  -> ujraepitesre jeloljuk (-replace)."
  REPLACE=(-replace=null_resource.cluster)
fi
echo

echo "2/5  Klaszter (elso szakasz: k3d + kubeconfig)"
tofu -chdir="$ENV_DIR" apply -auto-approve \
  "${REPLACE[@]+"${REPLACE[@]}"}" \
  -target=null_resource.cluster \
  -target=null_resource.metrics_server

echo "3/5  Platform (masodik szakasz: namespace-ek, kvota, Argo CD)"
tofu -chdir="$ENV_DIR" apply -auto-approve

echo "4/5  Kimenetek"
tofu -chdir="$ENV_DIR" output

KUBECONFIG_PATH=$(tofu -chdir="$ENV_DIR" output -raw kubeconfig_path)

# --------------------------------------------------------------------------- #
#  Argo CD bootstrap
#
#  Ez az EGYETLEN hely, ahol kezzel alkalmazunk eroforrast a klaszterbe:
#  az AppProject es a gyoker Application. Onnantol mindent az Argo CD telepit
#  a Gitbol (app-of-apps) - ez a GitOps hatara.
#
#  Enelkul a klaszterben fut egy Argo CD, de nulla Applicationnel.
# --------------------------------------------------------------------------- #
echo
echo "5/5  Argo CD bootstrap (AppProject + gyoker Application)"
if grep -q "OWNER/unitrack" deploy/argocd/apps/root.yaml; then
  echo "  FIGYELEM: a deploy/argocd/ fajlokban meg az OWNER helyorzo all."
  echo "  Az Argo CD nem tudja klonozni a repot, amig ezt at nem irod:"
  echo "    grep -rlZ 'OWNER/unitrack' . --exclude-dir=.git --exclude-dir=.venv \\"
  echo "      | xargs -0 sed -i 's|OWNER/unitrack|<felhasznalonev>/unitrack|g'"
  echo "  A bootstrapot kihagyom."
else
  KUBECONFIG="$KUBECONFIG_PATH" kubectl apply -f deploy/argocd/projects/unitrack.yaml
  KUBECONFIG="$KUBECONFIG_PATH" kubectl apply -f deploy/argocd/apps/root.yaml
  echo "  kesz - az Argo CD innentol a Gitbol szinkronizal"
fi
cat <<INFO

A klaszter kesz. A kovetkezo lepesek:

  export KUBECONFIG=${KUBECONFIG_PATH}
  make secrets-apply          # a SOPS-titkok klaszterbe juttatasa
  kubectl -n argocd get applications

Az Argo CD jelszava:
  kubectl -n argocd get secret argocd-initial-admin-secret \
    -o jsonpath='{.data.password}' | base64 -d; echo

INFO
