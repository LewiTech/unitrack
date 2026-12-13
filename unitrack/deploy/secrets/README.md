# Titokkezelés

**A repóban nincs és nem is lehet valódi hozzáférési titok** — ez a beadás
kötelező feltétele. A mechanizmus mégis teljes: a titkok SOPS-szal, age
kulccsal titkosítva verziózhatók, így a GitOps elv nem sérül (a kívánt
állapot a Gitben van), de a visszafejtő kulcs soha nem kerül be.

Részletes indoklás és az elvetett alternatívák: [ADR-0005](../../docs/adr/0005-titokkezeles.md).

## Mi van ebben a könyvtárban

| Fájl | Titkosított? | Mi ez |
|---|---|---|
| `app-secret.template.yaml` | **nem** | séma-dokumentáció, csak `CHANGE_ME` helyőrzőkkel |
| `ghcr-pull-secret.template.yaml` | **nem** | ugyanaz a privát registry pull-titkához |
| `app-secret.enc.yaml` | igen | **a te gépeden jön létre**, és commitolható |
| `ghcr-pull.enc.yaml` | igen | ugyanígy |

A `.template.yaml` fájlok szándékosan nyíltak: a nevükben sincs `.enc`, így a
`.sops.yaml` szabálya nem is illeszkedik rájuk, és nem lehet véletlenül
titkosítva/titkosítatlanul összekeverni őket.

## Első használat

```bash
make secrets-init
```

Ez a következőket teszi:

1. generál egy age kulcspárt `~/.config/sops/age/keys.txt` alá (ha még nincs),
2. beírja a **publikus** kulcsot a `.sops.yaml`-ba,
3. a sablonból valódi, véletlen titkokat generál,
4. SOPS-szal titkosítva kiírja: `deploy/secrets/app-secret.enc.yaml`,
5. kiírja a generált belépési jelszót — **ez az egyetlen alkalom, amikor látod**.

Ezután a `app-secret.enc.yaml` **commitolható**: a tartalma titkosított.

```bash
sops --decrypt deploy/secrets/app-secret.enc.yaml | head -5   # ellenőrzés
git add deploy/secrets/app-secret.enc.yaml .sops.yaml
git commit -m "chore: titkosított alkalmazás-titok"
```

## A titkok klaszterbe juttatása

```bash
make secrets-apply                 # mindkét környezetbe
make secrets-apply ENV=prod        # csak a prod namespace-be
```

A szkript visszafejt, és `kubectl apply`-jal létrehozza a Secretet a
megfelelő namespace-ben. A dev és a prod **külön Secret nevet** használ
(`unitrack-app`, illetve `unitrack-app-prod`) — ez a környezet-elkülönítés
egyik eleme.

## Rotáció

```bash
sops deploy/secrets/app-secret.enc.yaml    # szerkesztés a szerkesztődben
make secrets-apply
kubectl -n unitrack-dev rollout restart deploy/unitrack-api deploy/unitrack-worker
```

A rotáció git-művelet: a változás nyomon követhető, és visszaállítható.

## Miért nem Sealed Secrets vagy Vault

| Alternatíva | Miért nem |
|---|---|
| Sealed Secrets | egyenértékű, de a titok csak a klaszterben fejthető vissza — a helyi fejlesztést megnehezíti |
| HashiCorp Vault | önállóan üzemeltetendő rendszer; egy fős projektben az üzemeltetési teher nem indokolt |
| Titkok csak CI-változókban | a kívánt állapot nem lenne teljes a Gitben, és a GitOps elv sérülne |

## Mit lát a CI

A CI-nak **nincs** visszafejtő kulcsa, tehát a pipeline nem tud titkot
kiolvasni. A `gitleaks` viszont minden futásnál a teljes git history-t
vizsgálja — ha bárki véletlenül nyers titkot commitol, a kapu elbukik.
