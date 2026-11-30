"""
Lesson 1 — First Endpoints: Paths, Queries, Bodies, and Responses
=================================================================

Module 08_fastapi_service · Lesson 1 of 6 · Previous module: 07_api_clients_resilience · Next: validation_and_errors.py

Module 07 was about *calling* APIs. Now you build one. **FastAPI** turns ordinary,
type-hinted Python functions into HTTP endpoints. The type hints do three jobs at once:
they **validate** the request (using pydantic, module 04), **convert** it to Python
objects, and **document** the API. Interactive docs appear at ``/docs`` for free.

The example is a small notes API with create, read, update, and delete (CRUD).

What you will learn
-------------------
- ``app = FastAPI()`` and route decorators: ``@app.get``, ``@app.post``, ``@app.put``,
  ``@app.delete``.
- **Path parameters** (``/notes/{note_id}``) and **query parameters** (``?tag=work&limit=5``),
  with constraints via ``Annotated[int, Path(ge=1)]`` and ``Query(le=100)``.
- **Request bodies**: a pydantic model parameter is read from the JSON body.
- ``response_model`` and ``status_code`` (201 Created, 204 No Content), and
  ``HTTPException(404)`` for "not found".
- REST conventions: which method and status code fit which action.
- **TestClient**: call your app in-process, with no server and no network. The demo and
  the tests both use it.
- Running a real server with uvicorn, then exploring ``/docs`` and ``/openapi.json``.

Key concepts
------------
endpoint · route · path parameter · query parameter · request body · response model ·
status codes · CRUD · OpenAPI · TestClient · ASGI server (uvicorn)

Prerequisites
-------------
- Python 3.11 or newer. 04_pydantic_models (models, ``Field``). 07 lesson 1 (HTTP basics).
- FastAPI and uvicorn are an **optional extra** of this project. Install them once::

      pip install -e ".[dev,fastapi]"
      python -c "import fastapi; print(fastapi.__version__)"

How to run
----------
::

    # print a demo of requests and responses (uses TestClient, no server):
    python src/lpe/modules/08_fastapi_service/src/first_endpoints.py

    # start a real server, then open http://127.0.0.1:8000/docs (Ctrl+C to stop):
    python src/lpe/modules/08_fastapi_service/src/first_endpoints.py --serve

How to test
-----------
::

    python -m pytest tests/modules/test_08_fastapi_service.py -k first_endpoints

Try it yourself
---------------
1. Add ``GET /notes/search?q=...`` that matches ``q`` in the title or body. Why must it be
   declared *before* ``/notes/{note_id}``? (Try it the other way round.)
2. Add a ``PATCH /notes/{note_id}`` that updates only the fields that were sent
   (hint: ``model_dump(exclude_unset=True)``).
3. Start the server with ``--serve``, open ``/docs``, and create a note from the browser.
   Then look at ``/openapi.json``: where did each part of it come from?

Further reading
---------------
- FastAPI tutorial:        https://fastapi.tiangolo.com/tutorial/
- Path and query params:   https://fastapi.tiangolo.com/tutorial/path-params-numeric-validations/
- Response models:         https://fastapi.tiangolo.com/tutorial/response-model/
- Testing with TestClient: https://fastapi.tiangolo.com/tutorial/testing/
- HTTP methods and status codes (MDN): https://developer.mozilla.org/docs/Web/HTTP/Methods
"""

from __future__ import annotations

import sys
from typing import Annotated

from fastapi import FastAPI, HTTPException, Path, Query, status
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

# ======================================================================================
# Models: the shapes of request bodies and responses
# ======================================================================================


class NoteIn(BaseModel):
    """What a client sends to create or replace a note (no id: the server assigns it)."""

    title: str = Field(min_length=1, max_length=100, examples=["Buy milk"])
    body: str = ""
    tags: list[str] = Field(default_factory=list, max_length=10)


class Note(NoteIn):
    id: int


# ======================================================================================
# The app and its storage.
# A module-level dict keeps lesson 1 simple; lesson 3 replaces it with a dependency.
# ======================================================================================

app = FastAPI(title="Notes API", version="0.1.0", description="Lesson 1 of 08_fastapi_service")
NOTES: dict[int, Note] = {}


def reset_storage() -> None:
    """Used by tests and the demo to start from an empty store."""
    NOTES.clear()


def _get_or_404(note_id: int) -> Note:
    if note_id not in NOTES:
        # FastAPI turns this into a 404 response with {"detail": "..."}
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"note {note_id} not found"
        )
    return NOTES[note_id]


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Notes API. See /docs for the interactive documentation."}


@app.get("/notes")
def list_notes(
    tag: Annotated[str | None, Query(description="only notes with this tag")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[Note]:
    """``tag`` and ``limit`` are not in the path, so FastAPI reads them from the query string."""
    notes = [n for n in NOTES.values() if tag is None or tag in n.tags]
    return notes[:limit]


@app.get("/notes/{note_id}")
def get_note(note_id: Annotated[int, Path(ge=1)]) -> Note:
    """``{note_id}`` in the path + ``note_id: int`` here: "abc" or "0" is rejected with 422."""
    return _get_or_404(note_id)


@app.post("/notes", status_code=status.HTTP_201_CREATED)
def create_note(note: NoteIn) -> Note:
    """A pydantic model parameter is read from the JSON request body and validated."""
    new_id = max(NOTES, default=0) + 1
    NOTES[new_id] = Note(id=new_id, **note.model_dump())
    return NOTES[new_id]


@app.put("/notes/{note_id}")
def replace_note(note_id: Annotated[int, Path(ge=1)], note: NoteIn) -> Note:
    _get_or_404(note_id)
    NOTES[note_id] = Note(id=note_id, **note.model_dump())
    return NOTES[note_id]


@app.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: Annotated[int, Path(ge=1)]) -> None:
    _get_or_404(note_id)
    del NOTES[note_id]  # 204 No Content: success, and nothing to send back


def main() -> None:
    reset_storage()
    client = TestClient(app)  # calls the app directly: no server, no network

    def show(method: str, url: str, **kwargs: object) -> None:
        response = client.request(method, url, **kwargs)  # type: ignore[arg-type]
        body = response.json() if response.content else ""
        print(f"{method:6} {url:28} -> {response.status_code} {body}")

    show("GET", "/")
    show("POST", "/notes", json={"title": "Buy milk", "tags": ["home"]})
    show("POST", "/notes", json={"title": "Write report", "body": "Q3 numbers", "tags": ["work"]})
    show("GET", "/notes")
    show("GET", "/notes?tag=work")
    show("GET", "/notes/1")
    show("PUT", "/notes/1", json={"title": "Buy oat milk", "tags": ["home"]})
    show("DELETE", "/notes/2")
    show("GET", "/notes/2")
    show("GET", "/notes/abc")  # wrong type in the path -> 422
    show("POST", "/notes", json={"title": ""})  # fails Field(min_length=1) -> 422
    print("\nOpenAPI paths:", sorted(app.openapi()["paths"]))
    reset_storage()


def serve() -> None:
    import uvicorn  # imported here: only needed when actually serving

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    serve() if "--serve" in sys.argv else main()
