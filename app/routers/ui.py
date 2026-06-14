"""UI routes — server-rendered shells; live data is fetched by app.js via the
same REST API used by external clients."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from .. import config
from ..storage import store

router = APIRouter(tags=["ui"])
templates = Jinja2Templates(directory=str(config.BASE_DIR / "templates"))

_STATIC_DIR = config.BASE_DIR / "static"


def _static_ver() -> int:
    """Cache-busting token: newest mtime across static assets. Changes whenever
    a JS/CSS file changes, so browsers fetch fresh files after a deploy."""
    try:
        return int(max(f.stat().st_mtime for f in _STATIC_DIR.glob("*")))
    except ValueError:
        return 0


@router.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "currency": config.FIAT_CURRENCY,
            "poll_interval": config.POLL_INTERVAL_SECONDS,
            "provider": config.MARKET_PROVIDER,
            "static_ver": _static_ver(),
            "users": [u.username for u in store.all()],
        },
    )


@router.get("/overview", response_class=HTMLResponse)
async def overview_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="overview.html",
        context={
            "currency": config.FIAT_CURRENCY,
            "provider": config.MARKET_PROVIDER,
            "static_ver": _static_ver(),
            "users": [u.username for u in store.all()],
        },
    )


@router.get("/coin/{coin_id}", response_class=HTMLResponse)
async def coin_page(request: Request, coin_id: str) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="coin.html",
        context={
            "coin_id": coin_id,
            "currency": config.FIAT_CURRENCY,
            "provider": config.MARKET_PROVIDER,
            "static_ver": _static_ver(),
            "users": [u.username for u in store.all()],
        },
    )


@router.get("/portfolio/{username}", response_class=HTMLResponse)
async def portfolio_page(request: Request, username: str) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="portfolio.html",
        context={
            "username": username,
            "currency": config.FIAT_CURRENCY,
            "provider": config.MARKET_PROVIDER,
            "static_ver": _static_ver(),
            "users": [u.username for u in store.all()],
        },
    )
