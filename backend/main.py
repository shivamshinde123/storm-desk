from fastapi import FastAPI

app = FastAPI(title="Storm Desk")


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "Storm Desk", "status": "scaffold"}
