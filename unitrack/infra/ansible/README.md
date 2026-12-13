# Konfigurációkezelés (Ansible)

Az Ansible a **gép** állapotát állítja be: kernel-paraméterek, alap csomagok,
a `*.localhost` hostnevek, és a szükséges eszközök **felmérése**.

A klasztert az OpenTofu, az alkalmazást az Argo CD telepíti — a három réteg
felelőssége nem keveredik.

## Futtatás

```bash
cd infra/ansible
ansible-playbook -i inventory/local.yml site.yml
ansible-playbook -i inventory/local.yml site.yml --check   # próbafutás
```

## Csak beépített modulok

A szerepek **kizárólag `ansible.builtin.*` modulokat** használnak, külső
kollekció nélkül. A kernel-paraméterekhez kézenfekvő lenne az
`ansible.posix.sysctl`, de az galaxy-ról telepítendő kollekció — így a
playbook futtatásához és a linteléshez is egy extra lépés kellene.

Helyette egy fájl (`/etc/sysctl.d/99-unitrack.conf`) és egy **kezelő**
(handler), ami csak akkor futtat `sysctl --system`-et, ha a fájl valóban
változott. Ettől marad a második futás `changed=0`.

## Amit szándékosan NEM telepít

| Nem telepíti | Miért |
|---|---|
| Docker | disztribúció-specifikus, rendszergazdai döntés; a szerep ellenőrzi és érthető hibát ad |
| a bináris eszközöket (helm, tofu, trivy…) | binárisok rendszerkönyvtárba töltése checksum-ellenőrzést igényel; a szerep **felméri**, és megmondja, mi hiányzik |

Egy playbook, ami csendben letölt és `/usr/local/bin`-be ír tíz binárist az
internetről, rosszabb, mint egy, ami megmondja, mi hiányzik.
A `make tools-check` a részleteket is kiírja.

## Idempotencia

A második futásnak `changed=0`-t kell adnia:

```bash
make idempotency-check
```

Az eredmény a [docs/evidence/](../../docs/evidence/README.md)
fájlba kerül.
