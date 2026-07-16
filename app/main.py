from fastapi import FastAPI
from dotenv import load_dotenv
from app.db.database import Base, engine
from app.models import models  # noqa: F401 - ensures models are registered before create_all
from app.routers import documents, nodes, selections, generations

load_dotenv()

app = FastAPI(
    title="CT-200 QA Pipeline",
    description="Turns the CT-200 manual into a browsable, versioned tree, "
                "and generates QA test-case ideas with staleness tracking.",
)

Base.metadata.create_all(bind=engine)

app.include_router(documents.router)
app.include_router(nodes.router)
app.include_router(selections.router)
app.include_router(generations.router)


@app.get("/")
def root():
    return {"status": "ok", "service": "ct200-qa-pipeline"}
