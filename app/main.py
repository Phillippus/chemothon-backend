from fastapi import FastAPI

from app.api.auth import router as auth_router
from app.api.domains import router as domains_router
from app.api.regimens import router as regimens_router

app = FastAPI(
    title="ChemoThon API",
    description="Deterministic clinical dosing API backing the ChemoThon iOS/Android apps.",
    version="1.0.0",
)

app.include_router(domains_router)
app.include_router(regimens_router)
app.include_router(auth_router)


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}
