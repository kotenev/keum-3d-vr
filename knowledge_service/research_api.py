"""Optional read-only research API, independent of the frozen RAG application.

Run with: uvicorn knowledge_service.research_api:app --host 127.0.0.1 --port 8001
"""
from fastapi import FastAPI, HTTPException, Query

from knowledge_service.research import research_index

app = FastAPI(title="KEUM Research Evidence API")


def _response(**filters):
    try:
        return research_index(**filters)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, "Research evidence failed validation: " + str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "Research evidence is unavailable") from exc


@app.get("/research")
def research(concept_id: int | None = Query(None, ge=1),
             kind: str | None = Query(None, pattern="^(mathematical_theorem|mathematical_counterexample|empirical_hypothesis)$")):
    return _response(concept_id=concept_id, kind=kind)


@app.get("/research/{statement_id}")
def research_statement(statement_id: str):
    return _response(statement_id=statement_id)
