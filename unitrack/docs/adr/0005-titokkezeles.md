# ADR-0005 — SOPS + age

## Helyzet

A követelmény egyértelmű: **a repóban nem lehet valódi hozzáférési titok.**
Ugyanakkor a GitOps azt kéri, hogy a kívánt állapot a Gitben legyen — a titkok
is valahogy.

## Döntés

- A repóban **sablonok** vannak, helyőrzőkkel (`deploy/secrets/*.template.yaml`).
- A valódi titok helyben készül (`make secrets-init`), **age** kulccsal
  titkosítva, **SOPS**-szal.
- A **titkosított** fájl (`*.enc.yaml`) **commitolható és commitolandó** — a
  GitOps éppen ezt kívánja: a kívánt állapot a Gitben van. A tartalma
  titkosított, nyers titkot nem tartalmaz.
- A **privát age kulcs SOHA nem kerül a repóba** (`~/.config/sops/age/keys.txt`,
  és a `.gitignore` is kizárja). Ez a határ: a titkos *adat* mehet a Gitbe
  titkosítva, a *kulcs* nem.
- A klaszterbe a `make secrets-apply` juttatja be (visszafejt, majd alkalmaz).
- A **gitleaks** minden CI-futásban átvizsgálja a **teljes history-t**, nem csak
  a különbözetet.
- Az Argo CD AppProject `namespaceResourceBlacklist`-je kizárja a `Secret`-et:
  a GitOps vezérlősík **nem is tudna** titkot felülírni.

## Miért nem Sealed Secrets vagy External Secrets

| Alternatíva | Miért nem |
|---|---|
| **Sealed Secrets** | vezérlőt kell a klaszterbe telepíteni, és a visszafejtő kulcs **a klaszterben** él — ha a klasztert újraépítem (`make cluster-up`), a régi titkosított fájlok használhatatlanok. A SOPS kulcsa nálam van, így a helyreállítás nem függ a klasztertől. |
| **External Secrets** | külső titoktárat (Vault, AWS Secrets Manager) igényel — ez a projekt nem megy felhőbe |

A SOPS ezen felül **helyben visszafejthető** (`sops --decrypt`), tehát a
titkosított fájl tartalma felülvizsgálható anélkül, hogy a klaszterhez
hozzá kellene nyúlni.

## Következmény: egy kézi lépés

Tiszta gépen a `make secrets-init` **kötelező lépés**, nem hagyható ki — és a
helyreállításhoz az **age privát kulcsra** is szükség van, ami szándékosan
nincs a repóban. Ha a kulcs elvész, a titkosított fájlok használhatatlanok, és
a titkokat újra kell generálni. Ez benne van a
[helyreállítási forgatókönyvben](../runbook.md#helyreallitas).
A `app/config.py` nem indul el fejlesztői alapértékekkel a `prod` környezetben:
a `readinessMode: strict` miatt a pod nem lesz készen, ha a titkok hiányoznak.

Ezt a `scripts/verify-clean-clone.sh` és a CI `secrets` lépése is ellenőrzi.
