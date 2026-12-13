#!/usr/bin/env bash
# API token letrehozasa a probakhoz (chaos, k6).
#
# A token nyers erteke csak egyszer jelenik meg - ezert ez a szkript
# kozvetlenul exportalhato formaban adja ki.
set -euo pipefail
cd "$(dirname "$0")/.."

NAMESPACE="${NAMESPACE:-unitrack-dev}"
RELEASE="${RELEASE:-unitrack}"
NAME="${NAME:-proba-$(date -u +%Y%m%d)}"

TOKEN=$(kubectl -n "$NAMESPACE" exec "deploy/${RELEASE}-api" -- python - "$NAME" <<'PY'
import asyncio, sys
from app.config import get_settings
from app.db import get_session_factory
from app.models import TokenScope, User
from app.services import tokens as tokens_service
from sqlalchemy import select

async def main() -> None:
    factory = get_session_factory(get_settings())
    async with factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        if user is None:
            print("HIBA: nincs felhasznalo", file=sys.stderr)
            raise SystemExit(2)
        issued = await tokens_service.create_token(
            session, user.id, name=sys.argv[1], scope=TokenScope.WRITE
        )
        await session.commit()
        print(issued.plaintext)

asyncio.run(main())
PY
)

echo "$TOKEN" | tail -1
echo >&2
echo "Hasznalat:" >&2
echo "  export API_TOKEN=$(echo "$TOKEN" | tail -1)" >&2
