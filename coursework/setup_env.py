"""Generate local Docker Compose passwords once without displaying them."""
from pathlib import Path
from secrets import token_urlsafe

path = Path(__file__).resolve().with_name(".env")
try:
    with path.open("x", encoding="utf-8", newline="\n") as output:
        for key in ("DB_APP_PASSWORD", "DB_ADMIN_PASSWORD"):
            output.write(f"{key}={token_urlsafe(36)}\n")
except FileExistsError:
    print(".env already exists")
else:
    print("Created .env")
