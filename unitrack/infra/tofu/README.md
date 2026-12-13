# Infrastruktúra mint kód (OpenTofu)

Egyetlen konfiguráció, három dolgot hoz létre:

1. **k3d klaszter** — Kubernetes Dockerben, rögzített k3s verzióval
2. **platform** — namespace-ek (`unitrack-dev`, `unitrack-prod`, `observability`, `argocd`) és erőforráskeret
3. **Argo CD** — a GitOps vezérlősík

Az **alkalmazást nem ez telepíti**, hanem az Argo CD a Gitből. Ez a határ az
IaC és a GitOps között.

## Használat

```bash
make cluster-up      # init + plan + apply
make cluster-down    # elbontás
```

Vagy közvetlenül:

```bash
tofu -chdir=infra/tofu init
tofu -chdir=infra/tofu plan
tofu -chdir=infra/tofu apply
tofu -chdir=infra/tofu output
```

## Döntések

| Döntés | Miért |
|---|---|
| k3d (Kubernetes Dockerben) | bárhol újrajátszható, ahol Docker fut — költség nélkül; a javító is meg tudja ismételni |
| helyi állapotfájl | egy fős projektben a távoli állapottár külső szolgáltatást igényelne, és nem ad hozzá semmit |
| `null_resource` a klaszterhez | a k3d-hez nincs karbantartott OpenTofu provider; a k3d maga idempotens |
| a kvóta itt, nem a Helm chartban | a kvóta a *környezet* jellemzője, nem az alkalmazás kiadásáé — így egy hibás kiadás nem emelheti meg a saját kvótáját |

Az állapotfájlt a `.gitignore` kizárja.
