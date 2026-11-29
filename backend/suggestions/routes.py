"""AI place suggestions API.

GET  /api/suggestions/status                 — is it on, and the caller's preference
PUT  /api/suggestions/prefs                  — {use_history}
POST /api/trips/{trip_id}/plan/suggestions   — places for a stop or a day
POST /api/trips/{trip_id}/plan/suggestions/locate — one picked place on the map
POST /api/trips/{trip_id}/plan/arrange       — a proposed order and times for a day
POST /api/suggestions/trip-draft/destinations — where to go, for a wish with no destination
POST /api/suggestions/trip-draft             — a whole trip proposed from a description
POST /api/suggestions/trip-draft/refine      — the draft revised as the traveller asks
POST /api/suggestions/trip-draft/create      — the (edited) draft written as a trip

Suggestions are never written to the plan here: the traveller adds the ones
they want through the planner's own item API.
"""

from fastapi import APIRouter, Depends, HTTPException

from ..auth import get_current_user
from ..integrations.ai.client import AiBadAnswerError, AiNotConfiguredError, AiUnreachableError
from . import trip_draft
from .dto import (
    ArrangedItemDTO,
    ArrangeRequestDTO,
    ArrangeResponseDTO,
    DestinationOptionDTO,
    DestinationsDTO,
    DestinationsRequestDTO,
    LocatedDTO,
    LocateRequestDTO,
    StayPointDTO,
    SuggestionDTO,
    SuggestionsPrefsDTO,
    SuggestionsStatusDTO,
    SuggestRequestDTO,
    SuggestResponseDTO,
    TripDraftCreatedDTO,
    TripDraftCreateDTO,
    TripDraftDTO,
    TripDraftRefineDTO,
    TripDraftRequestDTO,
)
from .service import (
    DailyLimitError,
    NothingToArrangeError,
    PlaceUnknownError,
    SuggestionsUnavailableError,
    TripNotFoundError,
    suggestions_service,
)

router = APIRouter(tags=["suggestions"])


@router.get("/api/suggestions/status", response_model=SuggestionsStatusDTO)
def get_status(user: dict = Depends(get_current_user)):
    return SuggestionsStatusDTO(**suggestions_service.status(user["id"]))


@router.put("/api/suggestions/prefs", response_model=SuggestionsPrefsDTO)
def set_prefs(body: SuggestionsPrefsDTO, user: dict = Depends(get_current_user)):
    suggestions_service.set_use_history(user["id"], body.use_history)
    return body


@router.post("/api/trips/{trip_id}/plan/suggestions", response_model=SuggestResponseDTO)
def suggest(trip_id: str, body: SuggestRequestDTO, user: dict = Depends(get_current_user)):
    try:
        result = suggestions_service.suggest(
            trip_id,
            user["id"],
            stop_id=body.stop_id,
            day=body.date,
            interests=list(body.interests),
            wish=body.wish,
            exclude=body.exclude,
        )
    except SuggestionsUnavailableError:
        raise HTTPException(status_code=404, detail="ai_not_configured")
    except TripNotFoundError:
        raise HTTPException(status_code=404, detail="Trip not found")
    except PlaceUnknownError:
        raise HTTPException(status_code=422, detail="place_unknown")
    except DailyLimitError:
        raise HTTPException(status_code=429, detail="daily_limit")
    except AiNotConfiguredError:
        raise HTTPException(status_code=503, detail="ai_misconfigured")
    except AiUnreachableError:
        raise HTTPException(status_code=503, detail="ai_unreachable")
    except AiBadAnswerError:
        raise HTTPException(status_code=502, detail="ai_bad_answer")
    return SuggestResponseDTO(
        city=result["city"],
        day=result["day"],
        stay=StayPointDTO(**result["stay"]) if result.get("stay") else None,
        stay_without_pin=result.get("stay_without_pin"),
        suggestions=[SuggestionDTO(**s) for s in result["suggestions"]],
        unverified=result["unverified"],
    )


@router.post("/api/trips/{trip_id}/plan/suggestions/locate", response_model=LocatedDTO | None)
def locate(trip_id: str, body: LocateRequestDTO, user: dict = Depends(get_current_user)):
    """The map position of one suggestion being added; ``null`` when the map
    does not know it — the caller adds it without a pin."""
    try:
        found = suggestions_service.locate(
            trip_id, user["id"], stop_id=body.stop_id, day=body.date, name=body.name
        )
    except SuggestionsUnavailableError:
        raise HTTPException(status_code=404, detail="ai_not_configured")
    except TripNotFoundError:
        raise HTTPException(status_code=404, detail="Trip not found")
    except PlaceUnknownError:
        raise HTTPException(status_code=422, detail="place_unknown")
    return LocatedDTO(**found) if found else None


@router.post("/api/trips/{trip_id}/plan/arrange", response_model=ArrangeResponseDTO)
def arrange(trip_id: str, body: ArrangeRequestDTO, user: dict = Depends(get_current_user)):
    """A proposal only: the planner applies it when the traveller accepts."""
    try:
        result = suggestions_service.arrange(
            trip_id, user["id"], day=body.date, busy=[b.model_dump() for b in body.busy]
        )
    except SuggestionsUnavailableError:
        raise HTTPException(status_code=404, detail="ai_not_configured")
    except TripNotFoundError:
        raise HTTPException(status_code=404, detail="Trip not found")
    except PlaceUnknownError:
        raise HTTPException(status_code=422, detail="place_unknown")
    except NothingToArrangeError:
        raise HTTPException(status_code=422, detail="nothing_to_arrange")
    except DailyLimitError:
        raise HTTPException(status_code=429, detail="daily_limit")
    except AiNotConfiguredError:
        raise HTTPException(status_code=503, detail="ai_misconfigured")
    except AiUnreachableError:
        raise HTTPException(status_code=503, detail="ai_unreachable")
    except AiBadAnswerError:
        raise HTTPException(status_code=502, detail="ai_bad_answer")
    return ArrangeResponseDTO(
        day=result["day"],
        items=[ArrangedItemDTO(**i) for i in result["items"]],
        tip=result["tip"],
    )


def _ai_errors(fn):
    try:
        return fn()
    except SuggestionsUnavailableError:
        raise HTTPException(status_code=404, detail="ai_not_configured")
    except DailyLimitError:
        raise HTTPException(status_code=429, detail="daily_limit")
    except AiNotConfiguredError:
        raise HTTPException(status_code=503, detail="ai_misconfigured")
    except AiUnreachableError:
        raise HTTPException(status_code=503, detail="ai_unreachable")
    except AiBadAnswerError:
        raise HTTPException(status_code=502, detail="ai_bad_answer")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/api/suggestions/trip-draft", response_model=TripDraftDTO)
def propose_trip(body: TripDraftRequestDTO, user: dict = Depends(get_current_user)):
    """A proposal only: nothing is written until the traveller creates it."""
    draft = _ai_errors(
        lambda: trip_draft.propose(
            user["id"],
            where=body.where,
            start_date=body.start_date,
            nights=body.nights,
            pace=body.pace,
            interests=list(body.interests),
            wish=body.wish,
            leaving_from=body.leaving_from,
            regions=list(body.regions),
        )
    )
    return TripDraftDTO(**draft)


@router.post("/api/suggestions/trip-draft/refine", response_model=TripDraftDTO)
def refine_trip(body: TripDraftRefineDTO, user: dict = Depends(get_current_user)):
    """Still a proposal: nothing is written."""
    draft = _ai_errors(
        lambda: trip_draft.refine(
            user["id"],
            draft=body.draft.model_dump(),
            change=body.change,
            start_date=body.start_date,
            pace=body.pace,
            interests=list(body.interests),
        )
    )
    return TripDraftDTO(**draft)


@router.post(
    "/api/suggestions/trip-draft/create", status_code=201, response_model=TripDraftCreatedDTO
)
def create_trip_from_draft(body: TripDraftCreateDTO, user: dict = Depends(get_current_user)):
    trip_id = _ai_errors(lambda: trip_draft.create(user["id"], body.model_dump()))
    return TripDraftCreatedDTO(trip_id=trip_id)


@router.post("/api/suggestions/trip-draft/destinations", response_model=DestinationsDTO)
def suggest_destinations(body: DestinationsRequestDTO, user: dict = Depends(get_current_user)):
    """Options to choose from; nothing is written."""
    options = _ai_errors(
        lambda: trip_draft.destinations(
            user["id"],
            wish=body.wish,
            leaving_from=body.leaving_from,
            start_date=body.start_date,
            nights=body.nights,
            pace=body.pace,
            interests=list(body.interests),
            exclude=body.exclude,
            regions=list(body.regions),
        )
    )
    return DestinationsDTO(options=[DestinationOptionDTO(**o) for o in options])
