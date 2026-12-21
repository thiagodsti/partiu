import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import Response as RawResponse

from ..auth.audit_log import audit
from ..auth.session import get_current_user
from ..config import settings
from .domain import CalendarSubscription
from .dto import CreatedResponse, CreateSubscription, SubscriptionResponse, UpdateSubscription
from .service import CalendarSubscriptionService

router = APIRouter()
service = CalendarSubscriptionService()


def _session_user(request: Request, user=Depends(get_current_user)):
    if request.cookies.get("session") is None:
        raise HTTPException(403, "Sign in with a session to manage calendar feeds")
    return user


def _meta(item: CalendarSubscription):
    return SubscriptionResponse.model_validate(
        {
            "id": item.id,
            "name": item.name,
            "scope": item.scope,
            "trip_id": item.trip_id,
            "event_filters": list(item.event_filters),
            "created_at": item.created_at,
            "updated_at": item.updated_at,
        }
    )


@router.get("/api/calendar-subscriptions", response_model=list[SubscriptionResponse])
def list_subscriptions(user=Depends(_session_user)):
    return [_meta(item) for item in service.list_for_user(user["id"])]


@router.post("/api/calendar-subscriptions", response_model=CreatedResponse, status_code=201)
def create_subscription(payload: CreateSubscription, request: Request, user=Depends(_session_user)):
    if settings.DEMO_MODE:
        raise HTTPException(403, "Calendar subscriptions are disabled in demo mode")
    try:
        item, token = service.create(
            user["id"], payload.name, payload.scope, payload.trip_id, payload.event_filters
        )
    except LookupError:
        raise HTTPException(404, "Trip not found") from None
    except OverflowError:
        raise HTTPException(409, "Subscription limit reached") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    audit("calendar_subscription_created", user["id"], subscription_id=item.id)
    return CreatedResponse(
        **_meta(item).model_dump(), feed_path=f"/api/calendar-feeds/{token}/travel.ics"
    )


@router.patch("/api/calendar-subscriptions/{sub_id}", response_model=SubscriptionResponse)
def update_subscription(sub_id: int, payload: UpdateSubscription, user=Depends(_session_user)):
    changes = payload.model_dump(exclude_unset=True)
    try:
        item = service.update(user["id"], sub_id, changes)
    except LookupError:
        raise HTTPException(404, "Trip not found") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if item is None:
        raise HTTPException(404, "Subscription not found")
    audit("calendar_subscription_updated", user["id"], subscription_id=item.id)
    return _meta(item)


@router.post("/api/calendar-subscriptions/{sub_id}/regenerate", response_model=CreatedResponse)
def regenerate_subscription(sub_id: int, user=Depends(_session_user)):
    if settings.DEMO_MODE:
        raise HTTPException(403, "Calendar subscriptions are disabled in demo mode")
    result = service.rotate(user["id"], sub_id)
    if result is None:
        raise HTTPException(404, "Subscription not found")
    item, token = result
    audit("calendar_subscription_rotated", user["id"], subscription_id=item.id)
    return CreatedResponse(
        **_meta(item).model_dump(), feed_path=f"/api/calendar-feeds/{token}/travel.ics"
    )


@router.delete("/api/calendar-subscriptions/{sub_id}", status_code=204)
def delete_subscription(sub_id: int, user=Depends(_session_user)):
    if not service.delete(user["id"], sub_id):
        raise HTTPException(404, "Subscription not found")
    audit("calendar_subscription_deleted", user["id"], subscription_id=sub_id)
    return Response(status_code=204)


def _matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    return any(
        part.strip() == "*" or part.strip().removeprefix("W/") == etag
        for part in if_none_match.split(",")
    )


@router.api_route("/api/calendar-feeds/{token}/travel.ics", methods=["GET", "HEAD"])
def calendar_feed(token: str, request: Request):
    content = service.render(token)
    if content is None:
        return RawResponse(
            status_code=404, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        )
    body = content.encode("utf-8")
    etag = '"' + hashlib.sha256(body).hexdigest() + '"'
    headers = {
        "ETag": etag,
        "Cache-Control": "private, no-cache, max-age=0, must-revalidate",
        "Referrer-Policy": "no-referrer",
        "Content-Type": "text/calendar; charset=utf-8",
    }
    headers["Content-Length"] = str(len(body))
    if _matches(request.headers.get("if-none-match"), etag):
        headers.pop("Content-Length")
        return RawResponse(status_code=304, headers=headers)
    return RawResponse(
        content=None if request.method == "HEAD" else body,
        media_type="text/calendar; charset=utf-8",
        headers=headers,
    )
