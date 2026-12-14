"""POST /public/contact: the website's contact form. No sign-in (it's for visitors), so it is limited per IP address
and has a hidden field that people never fill in but form-filling bots do."""

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import client_ip_var
from app.core.db import get_session
from app.core.errors import TooManyRequests
from app.core.ratelimit import FailureLimiter
from app.modules.mail import contact

router = APIRouter(tags=["website"])

_per_ip = FailureLimiter(window_seconds=3600)


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr = Field(max_length=254)
    service: str = Field(min_length=1, max_length=100)
    budget: str = Field(default="", max_length=50)
    message: str = Field(min_length=10, max_length=3000)
    website: str = Field(default="", max_length=500)  # hidden in the form: filled in only by bots


@router.post("/public/contact", status_code=204, response_class=Response)
async def send_contact(body: ContactIn, session: AsyncSession = Depends(get_session)) -> Response:
    ip = client_ip_var.get()
    key = ip or "unknown"
    if _per_ip.count(key) >= get_settings().contact_max_per_hour:
        raise TooManyRequests("Too many messages from your connection. Please try again later or email us directly.")
    _per_ip.hit(key)
    if body.website.strip():  # a bot: looks sent to it, goes nowhere
        return Response(status_code=204)
    inquiry = contact.Inquiry(
        name=body.name.strip(),
        email=str(body.email),
        service=body.service.strip(),
        budget=body.budget.strip(),
        message=body.message.strip(),
    )
    await contact.send(session, inquiry, ip=ip)
    return Response(status_code=204)
