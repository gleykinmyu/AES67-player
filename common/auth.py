import hashlib, time, secrets, os, threading, json, ipaddress, tempfile
from collections import defaultdict, deque
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr, IPvAnyNetwork, ConfigDict

hasher = PasswordHasher()


class Credentials(BaseModel):
    password: SecretStr


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64)
    control: bool = False
    expires: int | None = Field(ge=60, le=31536000, default=86400)
    networks: list[IPvAnyNetwork] = Field(default_factory=list, max_length=32)


class Scope(Grant):
    scenes: set[int] = Field(min_length=1)


class PlayerScope(Grant):
    players: set[int] = Field(min_length=1)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def check(ok, code=403):
    if not ok:
        raise HTTPException(code, "Доступ запрещён")


class Auth:
    def __init__(self, root, *, v2=False):
        self.root = root
        self.origin = os.environ.get("PLAYER_ORIGIN", "https://localhost:8443")
        self.sessions = {}
        self.tokens = {}
        self.attempts = defaultdict(deque)
        self.lock = threading.RLock()
        self.idle = int(os.environ.get("PLAYER_IDLE", "3600"))
        self.absolute = int(os.environ.get("PLAYER_ABSOLUTE", "86400"))
        if not (1 <= self.idle <= self.absolute <= 31536000):
            raise ValueError("Срок сессии")
        self.path = root / "admin.hash"
        self.targets = "players" if v2 else "scenes"
        self.token_path = root / ("tokens-v2.json" if v2 else "tokens.json")
        if not self.path.exists():
            password = os.environ.get("PLAYER_PASSWORD")
            if not password or len(password) < 12:
                raise RuntimeError("Задайте пароль администратора")
            self.change(password)
        self.password = self.path.read_text().strip()
        if self.token_path.exists():
            doc = json.loads(self.token_path.read_text(encoding="utf-8"))
            if doc.get("generation") == digest(self.password):
                self.tokens = doc["tokens"]

    def store(self, tokens):
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.root, delete=False
        ) as f:
            json.dump(dict(generation=digest(self.password), tokens=tokens), f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, self.token_path)
        self.tokens = tokens

    def revoke(self, key):
        with self.lock:
            self.store({k: v for k, v in self.tokens.items() if v["id"] != key})

    def change(self, password):
        check(len(password) >= 12, 422)
        with self.lock:
            tmp = self.root / "admin.tmp"
            tmp.write_text(hasher.hash(password))
            tmp.chmod(0o600)
            tmp.replace(self.path)
            self.sessions.clear()
            self.tokens.clear()
            self.password = self.path.read_text().strip()

    def verify(self, password):
        try:
            return hasher.verify(self.password, password)
        except VerificationError:
            return False

    def valid(self, sid):
        s = self.sessions.get(sid)
        now = time.monotonic()
        if not s or now - s["start"] >= self.absolute or now - s["last"] >= self.idle:
            self.sessions.pop(sid, None)
            return None
        return s

    def login(self, req, response, credentials):
        check(req.headers.get("origin") == self.origin)
        now = time.monotonic()
        ip = req.client.host
        with self.lock:
            q = self.attempts[ip]
            while q and now - q[0] > 60:
                q.popleft()
            check(len(q) < 6, 429)
            q.append(now)
            check(self.verify(credentials.password.get_secret_value()), 401)
            q.clear()
            for k in list(self.sessions):
                self.valid(k)
            if len(self.sessions) >= 5:
                self.sessions.pop(next(iter(self.sessions)))
            sid = secrets.token_urlsafe(32)
            self.sessions[sid] = dict(
                id=secrets.token_hex(8),
                csrf=secrets.token_hex(24),
                start=now,
                last=now,
                ip=ip,
                client=req.headers.get("user-agent", "")[:180],
            )
            response.set_cookie(
                "sid",
                sid,
                secure=True,
                httponly=True,
                samesite="strict",
                max_age=self.absolute,
            )
            return {"csrf": self.sessions[sid]["csrf"]}

    def session(self, req):
        with self.lock:
            s = self.valid(req.cookies.get("sid"))
            check(s, 401)
            if req.method != "GET":
                check(
                    req.headers.get("origin") == self.origin
                    and req.headers.get("x-csrf") == s["csrf"]
                )
                s["last"] = time.monotonic()
            return s

    def permission(self, req, write=False):
        token = req.headers.get("authorization", "")
        if not token:
            self.session(req)
            return None
        check(os.getenv("PLAYER_TOKENS") == "1" and token.startswith("Bearer "))
        with self.lock:
            item = self.tokens.get(digest(token[7:]))
            check(item and (item["until"] is None or time.time() < item["until"]), 401)
            check(not write or item["control"])
            if item["networks"]:
                try:
                    address = ipaddress.ip_address(req.client.host)
                except ValueError:
                    raise HTTPException(403, "Недоступный адрес")
                check(
                    any(
                        address in ipaddress.ip_network(net) for net in item["networks"]
                    )
                )
            return set(item[self.targets])

    def issue(self, scope):
        check(os.getenv("PLAYER_TOKENS") == "1")
        secret = secrets.token_urlsafe(32)
        key = digest(secret)
        with self.lock:
            item = dict(
                scope.model_dump(mode="json"),
                id=key[:16],
                until=time.time() + scope.expires if scope.expires else None,
            )
            self.store({**self.tokens, key: item})
        return dict(secret=secret, id=key[:16])
