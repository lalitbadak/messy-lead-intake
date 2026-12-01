from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI()


@app.get("/", response_class=HTMLResponse)
def home():
    return "<h1>Messy Lead Intake &amp; Triage</h1>"


@app.get("/api/health")
def health():
    return {"status": "ok"}