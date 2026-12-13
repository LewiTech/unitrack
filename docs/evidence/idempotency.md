# Ansible idempotencia

> **Generált bizonyíték.** Ezt a fájlt a `scripts/idempotency-check.sh` írta.
> Újrajátszás: `make idempotency-check`

| | |
|---|---|
| Futtatás ideje | 2026-12-13 22:03:08 UTC |
| Első futás | `changed=0` |
| Második futás | `changed=0` |
| Eredmény | idempotens |

## Második futás kimenete

```
ok: [localhost] => {
    "msg": "A kornyezet kesz. Kovetkezo: make cluster-up"
}

PLAY RECAP *********************************************************************
localhost                  : ok=13   changed=0    unreachable=0    failed=0    skipped=1    rescued=0    ignored=0   


TASKS RECAP ********************************************************************
Sunday 13 December 2026  23:03:08 +0100 (0:00:00.021)       0:00:20.227 ******* 
=============================================================================== 
tools : A telepitett valtozatok felmerese ------------------------------- 8.33s
common : Alapveto csomagok ---------------------------------------------- 2.99s
common : A hostnevek felvetele a /etc/hosts-ba -------------------------- 2.50s
Gathering Facts --------------------------------------------------------- 1.74s
common : Kernel-parameterek a kontenerek szamara ------------------------ 1.59s
common : Kernelmodulok a halozathoz ------------------------------------- 1.13s
docker : A Docker meglete ----------------------------------------------- 0.88s
docker : A Docker daemon elerheto-e ------------------------------------- 0.63s
tools : Osszefoglalo a telepitett eszkozokrol --------------------------- 0.18s
tools : A hianyzo eszkozok listaja es a telepitesi utmutato ------------- 0.07s
A tamogatott rendszer ellenorzese --------------------------------------- 0.05s
docker : A Docker valtozata --------------------------------------------- 0.04s
docker : Figyelmeztetes, ha nincs Docker -------------------------------- 0.03s
Kovetkezo lepes --------------------------------------------------------- 0.02s```

## Amit ez bizonyít

A konfigurációkezelés **újrafuttatható**: a második futás nem változtat
semmit. Enélkül nem lehetne megmondani, hogy a gép a kívánt állapotban
van-e, vagy csak a legutóbbi futás véletlenül így hagyta.
