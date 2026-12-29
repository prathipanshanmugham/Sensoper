"""A throw-away Sensoper on this computer, with its data in memory only, for the tests that speak HTTP.

They start it themselves (see http_env). By hand: `python tests/local_server.py 8099`; it says how to sign in.
Nothing is kept and nothing real is touched."""
from __future__ import annotations

import asyncio
import atexit
import contextlib
import os
import pathlib
import secrets
import socket
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ADMIN, MANAGER, STAFF = "admin@sensoper.com", "qa_mgr_iter46@sensoper.com", "qa_staff_iter46@sensoper.com"


def start() -> None:
    """Starts it in the background, waits until it answers, and tells the tests where it is and how to sign in."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    pw = "pw-" + secrets.token_hex(8)
    os.environ.update({"TEST_ADMIN_EMAIL": ADMIN, "TEST_MANAGER_EMAIL": MANAGER, "TEST_STAFF_EMAIL": STAFF, "TEST_ADMIN_PASSWORD": pw, "TEST_MANAGER_PASSWORD": pw, "TEST_STAFF_PASSWORD": pw,
                       "REACT_APP_BACKEND_URL": f"http://127.0.0.1:{port}", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
    env = {k: v for k, v in os.environ.items() if k not in ("MONGO_URL", "DB_NAME", "JWT_SECRET", "ADMIN_EMAIL", "ADMIN_PASSWORD", "STORAGE_ROOT", "COOKIE_SECURE")}
    log = tempfile.NamedTemporaryFile("w+", suffix=".log", delete=False)
    p = subprocess.Popen([sys.executable, str(HERE / "local_server.py"), str(port)], env=env, stdout=subprocess.PIPE, stderr=log, text=True)
    atexit.register(p.terminate)
    if "READY" not in (p.stdout.readline() or ""):
        raise RuntimeError(f"The local test server didn't start. See {log.name}")


def run(port: int) -> None:
    pw = os.environ.get("TEST_ADMIN_PASSWORD") or "pw-" + secrets.token_hex(4)
    sys.path[:0] = [str(HERE.parent), str(HERE)]
    os.environ.update({"MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "http-tests", "JWT_SECRET": secrets.token_hex(32), "ADMIN_EMAIL": ADMIN, "ADMIN_PASSWORD": pw, "STORAGE_ROOT": tempfile.mkdtemp()})
    import mongomock_motor
    import motor.motor_asyncio
    motor.motor_asyncio.AsyncIOMotorClient = mongomock_motor.AsyncMongoMockClient
    import guard

    @contextlib.asynccontextmanager
    async def twice_is_fine(*_, **__):          # the tests save the same thing again on purpose
        yield
    guard.not_twice = twice_is_fine
    import uvicorn

    import core
    import server

    async def forget_wrong_passwords():          # and they type wrong ones on purpose
        while True:
            await core.db.login_attempts.delete_many({})
            await asyncio.sleep(0.15)

    async def main():
        web = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="error"))
        t = asyncio.create_task(web.serve())
        while not web.started and not t.done():
            await asyncio.sleep(0.1)
        for email, name, role in ((MANAGER, "QA Manager", "manager"), (STAFF, "QA Staff", "staff")):
            await core.db.users.insert_one({"email": email, "name": name, "role": role, "password_hash": core.hash_password(pw), "active": True, "created_at": "2026-01-01T00:00:00+00:00"})
        calm = asyncio.create_task(forget_wrong_passwords())
        print("READY", flush=True)
        if not os.environ.get("TEST_ADMIN_PASSWORD"):
            print(f"http://127.0.0.1:{port}  sign in as {ADMIN} with {pw}", flush=True)
        await t
        calm.cancel()
    asyncio.run(main())


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else 8099)
