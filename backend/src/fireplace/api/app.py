from fastapi import FastAPI

app = FastAPI(title="Fireplace")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
