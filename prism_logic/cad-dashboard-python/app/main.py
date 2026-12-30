from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from app.auth import _AuthRedirectException, auth_redirect_handler, set_session_cookie
from app.config import BASE_DIR, settings as app_settings
from app.routers import (
    api_v1,
    auth,
    clients,
    dashboard,
    developers,
    gst,
    homepage_editor,
    inbox,
    incoming_orders,
    invoices,
    portfolio,
    projects,
    settings,
    studio,
    team,
    transfer,
)

app = FastAPI(title="CADONCE Python Dashboard", version="2.0.0")

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.add_exception_handler(_AuthRedirectException, auth_redirect_handler)

for _router_mod in (
    api_v1,
    auth,
    clients,
    dashboard,
    developers,
    gst,
    homepage_editor,
    inbox,
    incoming_orders,
    invoices,
    portfolio,
    projects,
    settings,
    studio,
    team,
    transfer,
):
    _tpl = getattr(_router_mod, "templates", None)
    if _tpl is not None:
        _tpl.env.globals["ga_id"] = app_settings.GA_ID


@app.middleware("http")
async def refresh_cookie_middleware(request: Request, call_next):
    response = await call_next(request)
    refreshed = getattr(request.state, "refreshed_tokens", None)
    if refreshed:
        set_session_cookie(response, refreshed[0], refreshed[1])
    return response


app.include_router(api_v1.router)
app.include_router(developers.router)
app.include_router(auth.router)
app.include_router(clients.router)
app.include_router(studio.router)
app.include_router(projects.router)
app.include_router(team.router)
app.include_router(gst.router)
app.include_router(settings.router)
app.include_router(invoices.router)
app.include_router(inbox.router)
app.include_router(transfer.router)
app.include_router(portfolio.router)
app.include_router(homepage_editor.router)
app.include_router(incoming_orders.router)
app.include_router(dashboard.router)
