"""HTTP side of OpenID Connect sign-in (the flow itself is in oidc.py).

  POST /api/auth/oidc/start     -> where to send the browser, plus the flow cookie
  GET  /api/auth/oidc/callback  -> the provider sends the browser back here
  POST /api/auth/oidc/confirm   -> the installed app's handoff, confirmed in the
                                   provider's window (a plain HTML form)
  POST /api/auth/oidc/poll      -> the installed app collecting its session
  POST /api/auth/oidc/unlink    -> forget the linked identity

The callback answers with redirects into the SPA (`#/login?oidc=done`,
`#/settings?oidc=linked`, `...?oidc_error=<code>`) when it is the browser that
started the flow, and with small self-contained pages when it is the installed
app's provider window, which the person just closes.
"""

import html
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from ..limiter import limiter
from .oidc import FLOW_TTL_SECONDS, OidcError, oidc_service
from .routes import SECURE_COOKIES, _me_dto, _set_session_cookie
from .session import create_session_cookie, get_current_user, resolve_user_id

router = APIRouter(prefix="/api/auth/oidc", tags=["auth"])

_FLOW_COOKIE = "oidc_flow"


class OidcStartRequestDTO(BaseModel):
    purpose: Literal["login", "link"] = "login"
    # True from the installed app (standalone PWA), whose provider window does
    # not share its cookies: the session is then collected by polling.
    handoff: bool = False


class OidcStartResponseDTO(BaseModel):
    authorization_url: str
    # Shown by the installed app, confirmed in the provider window. Null when
    # the same browser comes back, which needs no confirmation.
    confirm_code: str | None = None


def _redirect_uri(request: Request) -> str:
    from ..config import settings

    if settings.OIDC_REDIRECT_URI:
        return settings.OIDC_REDIRECT_URI
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    return f"{scheme}://{request.url.netloc}/api/auth/oidc/callback"


def _clear_flow_cookie(response: Response) -> None:
    response.delete_cookie(_FLOW_COOKIE, httponly=True, samesite="lax", secure=SECURE_COOKIES)


def _portuguese(request: Request) -> bool:
    return request.headers.get("accept-language", "").lower().startswith("pt")


def _page(request: Request, title_en: str, title_pt: str, body: str, status: int = 200):
    title = title_pt if _portuguese(request) else title_en
    return HTMLResponse(
        f"""<!doctype html>
<html lang="{"pt-BR" if _portuguese(request) else "en"}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Partiu</title>
<style>
body{{font-family:system-ui,sans-serif;display:flex;min-height:100vh;align-items:center;
justify-content:center;margin:0;padding:1.5rem;background:#f4f5f7;color:#1c1e21}}
main{{max-width:22rem;background:#fff;border-radius:12px;padding:1.5rem;
box-shadow:0 4px 24px rgba(0,0,0,.12);text-align:center}}
h1{{font-size:1.25rem;margin:0 0 .75rem}} p{{margin:.5rem 0;line-height:1.4}}
.code{{font-size:2rem;font-weight:700;letter-spacing:.3em;margin:1rem 0}}
button{{font:inherit;font-weight:600;border:0;border-radius:8px;padding:.75rem 1.25rem;
background:#0b6bcb;color:#fff;width:100%;margin-top:.75rem}}
@media (prefers-color-scheme:dark){{body{{background:#16181c;color:#e8eaed}}
main{{background:#22252a}}}}
</style></head><body><main><h1>{html.escape(title)}</h1>{body}</main></body></html>""",
        status_code=status,
    )


def _message(request: Request, en: str, pt: str) -> str:
    return f"<p>{html.escape(pt if _portuguese(request) else en)}</p>"


def _error_target(purpose: str) -> str:
    return "/#/settings" if purpose == "link" else "/#/login"


@router.post("/start", response_model=OidcStartResponseDTO)
@limiter.limit("20/minute")
def start(request: Request, body: OidcStartRequestDTO, response: Response):
    user_id: int | None = None
    if body.purpose == "link":
        user_id = resolve_user_id(request)
    try:
        result = oidc_service.start(body.purpose, body.handoff, _redirect_uri(request), user_id)
    except OidcError as e:
        raise HTTPException(status_code=e.status_code, detail=e.code)
    response.set_cookie(
        _FLOW_COOKIE,
        result.flow_token,
        httponly=True,
        samesite="lax",
        secure=SECURE_COOKIES,
        max_age=FLOW_TTL_SECONDS,
    )
    return OidcStartResponseDTO(
        authorization_url=result.authorization_url, confirm_code=result.confirm_code
    )


@router.get("/callback", name="oidc_callback")
@limiter.limit("20/minute")
def callback(
    request: Request,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
):
    flow_state = oidc_service.flow_state_from_token(request.cookies.get(_FLOW_COOKIE))
    same_browser = flow_state is not None and flow_state == state
    try:
        result = oidc_service.callback(state, code, error, flow_state, _redirect_uri(request))
    except OidcError as e:
        if same_browser:
            redirect = RedirectResponse(f"{_error_target(e.purpose)}?oidc_error={e.code}", 303)
            _clear_flow_cookie(redirect)
            return redirect
        return _page(
            request,
            "Sign-in failed",
            "Não deu para entrar",
            _message(
                request,
                "Close this window and try again from the Partiu app.",
                "Feche esta janela e tente de novo pelo app do Partiu.",
            ),
            status=400,
        )

    if result.confirm_code is not None:
        state_field = html.escape(result.state or "")
        token_field = html.escape(result.confirm_token or "")
        body = (
            _message(
                request,
                "Does the Partiu app show this code?",
                "O app do Partiu está mostrando este código?",
            )
            + f'<p class="code">{html.escape(result.confirm_code)}</p>'
            + '<form method="post" action="/api/auth/oidc/confirm">'
            + f'<input type="hidden" name="state" value="{state_field}">'
            + f'<input type="hidden" name="token" value="{token_field}">'
            + f'<button type="submit">{"Sim, entrar" if _portuguese(request) else "Yes, sign in"}</button>'
            + "</form>"
            + _message(
                request,
                "If it doesn't, close this window: someone else started this sign-in.",
                "Se não estiver, feche esta janela: outra pessoa iniciou este login.",
            )
        )
        return _page(request, "Confirm sign-in", "Confirmar login", body)

    assert result.user_id is not None
    if result.purpose == "link":
        redirect = RedirectResponse("/#/settings?oidc=linked", 303)
    else:
        redirect = RedirectResponse("/#/login?oidc=done", 303)
        _set_session_cookie(redirect, create_session_cookie(result.user_id))
        from .audit_log import audit

        audit("login", user_id=result.user_id, method="oidc")
    _clear_flow_cookie(redirect)
    return redirect


@router.post("/confirm")
@limiter.limit("20/minute")
def confirm(request: Request, state: str = Form(...), token: str = Form("")):
    try:
        oidc_service.confirm(state, token)
    except OidcError:
        return _page(
            request,
            "Sign-in expired",
            "O login expirou",
            _message(
                request,
                "Close this window and try again from the Partiu app.",
                "Feche esta janela e tente de novo pelo app do Partiu.",
            ),
            status=400,
        )
    return _page(
        request,
        "Done",
        "Pronto",
        _message(
            request,
            "Close this window: the Partiu app is signing you in.",
            "Pode fechar esta janela: o app do Partiu já vai entrar.",
        ),
    )


@router.post("/poll")
@limiter.limit("120/minute")
def poll(request: Request):
    flow_state = oidc_service.flow_state_from_token(request.cookies.get(_FLOW_COOKIE))
    try:
        result = oidc_service.poll(flow_state)
    except OidcError as e:
        response = JSONResponse({"detail": e.code, "purpose": e.purpose}, status_code=e.status_code)
        _clear_flow_cookie(response)
        return response

    if result.status == "pending":
        return JSONResponse({"status": "pending"}, status_code=202)

    assert result.user_id is not None
    if result.purpose == "link":
        response = JSONResponse({"status": "linked"})
    else:
        from .audit_log import audit
        from .service import auth_service

        audit("login", user_id=result.user_id, method="oidc")
        summary = auth_service.get_me_by_id(result.user_id)
        response = JSONResponse(_me_dto(summary).model_dump())
        _set_session_cookie(response, create_session_cookie(result.user_id))
    _clear_flow_cookie(response)
    return response


@router.post("/unlink")
def unlink(user: dict = Depends(get_current_user)):
    try:
        oidc_service.unlink(user["id"])
    except OidcError as e:
        raise HTTPException(status_code=e.status_code, detail=e.code)
    return {"ok": True}
