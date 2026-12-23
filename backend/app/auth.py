import hashlib, hmac, os, secrets, time
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .db import connect

TOKEN_SECONDS = 24 * 3600
bearer = HTTPBearer(auto_error=False)

def secret() -> str:
    value = os.getenv("JWT_SECRET", "")
    if len(value) < 32:
        raise RuntimeError("Set JWT_SECRET to at least 32 characters")
    return value

def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{key.hex()}"

def check_password(password: str, stored: str) -> bool:
    salt = bytes.fromhex(stored.split(":")[0])
    return hmac.compare_digest(hash_password(password, salt), stored)

def make_token(user_id: str) -> str:
    return jwt.encode({"sub": user_id, "exp": int(time.time()) + TOKEN_SECONDS}, secret(), algorithm="HS256")

def get_db():
    con = connect()
    try:
        yield con
    finally:
        con.close()

def user_from_token(con, token: str):
    """The user row for a valid token, else None. REST and MCP both use this."""
    try:
        user_id = jwt.decode(token, secret(), algorithms=["HS256"], options={"require": ["exp", "sub"]})["sub"]
    except jwt.InvalidTokenError:
        return None
    return con.execute("select * from users where id = ?", (user_id,)).fetchone()

def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer), con=Depends(get_db)):
    user = user_from_token(con, cred.credentials) if cred else None
    if user is None:
        raise HTTPException(401, "Invalid or missing token", {"WWW-Authenticate": "Bearer"})
    return user
