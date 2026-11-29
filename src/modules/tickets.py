import base64
from datetime import datetime, timezone
from io import BytesIO

import qrcode
from fasthtml import common as fh
from monsterui import all as mui
from qrcode.image.styledpil import StyledPilImage
from qrcode.image.styles.moduledrawers.pil import CircleModuleDrawer

from src.components import TIMEZONE, with_layout
from src.components.app_factory import make_app
from src.models.events import Attendance, Event
from src import components as mu

from functools import partial

rt = make_app("tickets")


def make_qr(data: str):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=2)
    qr.add_data(data)

    img = qr.make_image(
        image_factory=StyledPilImage,
        module_drawer=CircleModuleDrawer(),
    )

    buffer = BytesIO()
    img.save(buffer, format="png")
    buffer.seek(0)

    return buffer.read()


@rt("/qr")
def qr(session, event_id: int):
    Attendance(event_id, session["id"], downloaded_ticket=datetime.now(TIMEZONE).isoformat()).upsert(session["auth"])
    return fh.Response(
        make_qr(f"https://mms-events.vercel.app/tickets/verify/{event_id}/{session['id']}"),
        media_type="image/png",
        headers={"Content-Disposition": f"attachment; filename=ticket-{event_id}_{session['id'][:5]}.png"},
    )


@rt("/{event_id}")
@with_layout(title="Bilet na Wydarzenie")
def tickets(session, event_id: int):
    return mui.DivCentered(
        mui.Card(
            fh.A(
                fh.Img(
                    src="data:image/png;base64,"
                    + base64.b64encode(
                        make_qr(f"https://mms-events.vercel.app/tickets/verify/{event_id}/{session['id']}")
                    ).decode()
                ),
                mu.Button("Pobierz bilet", cls=mu.ButtonT.link),
                href=f"/tickets/qr?event_id={event_id}",
            ),
            footer=mui.DivFullySpaced(
                fh.A(
                    mu.Button("Przygotowania", cls=mu.ButtonT.primary, submit=False),
                    href=f"/contributions/{event_id}",
                ),
                fh.A(
                    mu.Button("Zostaw Feedback", cls=mu.ButtonT.secondary, submit=False),
                    href=f"/forms/feedback/{event_id}",
                ),
            ),
        )
    )


@rt("/log_qr/{event_id}/{user_id}")
def log_qr(session, event_id: int, user_id: str):
    from src.models.meta import users
    from src.modules.login import supa
    from urllib.parse import quote

    user = users.maybe_one(users.select(session["auth"]).eq("event_id", event_id).eq("id", user_id))
    supa.auth.sign_out()
    access_token = supa.auth.admin.generate_link({"type": "magiclink", "email": user.email}).properties.hashed_token
    return fh.Img(
        src="data:image/png;base64,"
        + base64.b64encode(
            make_qr(
                f"https://mms-events.vercel.app/login/verify?access_token={access_token}&type=email&redirect={quote('/character')}"
            )
        ).decode()
    )


def _verify(session, event_id: int, user_id: int):
    from src.modules.events import Event

    org = Event.select(session["auth"], "user_id, start_time").eq("id", event_id).maybe_single().execute().data
    if session["id"] != org["user_id"]:
        return mu.Button("Tylko organizator może zweryfikować dostęp", cls=mu.ButtonT.secondary)
    if datetime.fromisoformat(org["start_time"]).date() > datetime.now(TIMEZONE).date():
        return mu.Button("Dostęp do wydarzenia można zweryfikować tylko w dniu wydarzenia!", cls=mu.ButtonT.warning)
    companions = partial(
        mui.LabelInput,
        label="+1",
        id="amount",
        type="number",
        inputmode="numeric",
        min=0,
        hx_swap="replace",
        hx_target="innerHTML",
    )
    if attendance := Attendance(event_id, user_id).already_verified(session):
        return (
            mu.Button("Dostęp został już zweryfikowany", cls=mu.ButtonT.warning),
            mui.Form(
                companions(value=attendance.data.get("companions")),
                mu.Button(
                    "Dodaj gości",
                    hx_post=f"/tickets/verify/companions/{event_id}/{user_id}",
                    hx_target="#amount",
                    hx_swap="outerHTML",
                    cls=mu.ButtonT.secondary,
                ),
            ),
        )
    Attendance(event_id, user_id, authorized_by=session["id"], arrived=datetime.now(TIMEZONE).isoformat()).upsert(
        session["auth"]
    )
    return (
        mu.Button("Zweryfikowano dostęp!", cls=mu.ButtonT.primary),
        mui.Form(
            companions(),
            mu.Button(
                "Dodaj gości",
                hx_post=f"/tickets/verify/companions/{event_id}/{user_id}",
                hx_target="#amount",
                hx_swap="outerHTML",
                cls=mu.ButtonT.secondary,
            ),
        ),
    )


@rt("/verify/companions/{event_id}/{user_id}")
def companions(session, event_id: int, user_id: str, amount: int):
    Attendance(event_id, user_id, authorized_by=session["id"], companions=amount).upsert(session["auth"])
    return mu.Button(f"Dodano +1 w liczbie {amount}")


@rt("/attendance/verify/payment/{event_id}/{user_id}")
def payment(session, event_id: int, user_id: str, amount: int = None):
    Attendance(event_id, user_id, authorized_by=session["id"], paid=datetime.now(TIMEZONE).isoformat()).upsert(
        session["auth"]
    )
    return mu.Button("Opłacono")


@rt("/companions/{event_id}/{user_id}")
def companion_count(session, event_id: int, user_id: str, amount: int, dry_run: bool = False):
    amount = max(int(amount), 0)
    if not dry_run:
        Attendance(event_id, user_id, authorized_by=session["id"], companions=amount).upsert(session["auth"])
    return mui.DivHStacked(
        mu.Button(
            "-",
            hx_post=f"/tickets/companions/{event_id}/{user_id}?amount={amount - 1}",
            hx_target=f"#amount-{user_id}",
            hx_swap="innerHTML",
            cls=mu.ButtonT.circle + "max-w-[20px] space-x-1",
        ),
        mui.DivCentered(amount),
        mu.Button(
            "+",
            hx_post=f"/tickets/companions/{event_id}/{user_id}?amount={amount + 1}",
            hx_target=f"#amount-{user_id}",
            hx_swap="innerHTML",
            cls=mu.ButtonT.circle + "max-w-[20px] space-x-1",
        ),
        id=f"amount-{user_id}",
    )


@rt("/verify/{event_id}/{user_id}")
def verify(session, event_id: int, user_id: str):
    return mui.DivCentered(_verify(session, event_id, user_id))


@rt("/attendance/leave/{event_id}/{user_id}")
def leave(session, event_id: int, user_id: str):
    dt = datetime.now(TIMEZONE)
    Attendance(event_id, user_id, authorized_by=session["id"], left=dt.isoformat()).upsert(session["auth"])
    return mui.DivCentered(dt.strftime("%m/%d %H:%M"))


@rt("/attendance/{event_id}/emails")
def attendance_emails(session, event_id: int):
    r = Event.get_one(Event.select(session["auth"]).eq("id", event_id)).guest_emails(session)
    return fh.Ol(fh.Li(i.email, cls=mui.ListT.decimal) for i in r)


@rt("/attendance/{event_id}/add")
def attendance_add(session, event_id: int, user_id: str):
    Attendance(event_id=event_id, user_id=user_id, arrived=datetime.now(tz=TIMEZONE).isoformat()).upsert(
        session["auth"]
    )


@rt("/attendance/{event_id}")
@with_layout(title="Lista uczestników")
def attendance_list(session, event_id: int):
    guests = Attendance.get(
        Attendance.select(session["auth"], "*, user_data:users!user_id (display_name, event_id)")
        .eq("event_id", event_id)
        .eq("user_data.event_id", event_id)
    )
    event = Event.get_one(Event.select(session["auth"]).eq("id", event_id))
    earliest = min([g.arrived for g in guests if g.arrived] or [datetime.now(TIMEZONE)])
    latest = max([g.left for g in guests if g.left] or [datetime.now(TIMEZONE)])
    end = (latest - earliest).total_seconds()
    sorted_guests = sorted(
        [
            {
                "arrived": (g.arrived or datetime.fromtimestamp(0, timezone.utc))
                .astimezone(TIMEZONE)
                .strftime("%m/%d %H:%M"),
                "companions": (g.companions or 0) + (1 if g.arrived else 0),
                "name": g.user_data.get("display_name") or g.user_id,
                "user_id": g.user_id,
                "left": g.left.astimezone(TIMEZONE).strftime("%m/%d %H:%M")
                if g.left
                else (None if g.arrived else False),
                "start_at": ((g.arrived or datetime.now(TIMEZONE)) - earliest).total_seconds() / end * 100
                if g.arrived
                else None,
                "end_at": ((g.left or datetime.now(TIMEZONE)) - earliest).total_seconds() / end * 100
                if g.left
                else None,
                "feedback": g.feedback_filled.astimezone(TIMEZONE).strftime("%m/%d %H:%M")
                if g.feedback_filled
                else None,
                "paid": g.paid,
            }
            for g in guests
            if not g.withdrew
        ],
        key=lambda k: k["arrived"],
        reverse=True,
    )
    num = sum([i["companions"] for i in sorted_guests]) + 1
    missing = sum(1 for i in sorted_guests if not i["companions"]) + 1
    from src.modules.profile import Profile

    header = [
        "Goście",
    ]
    if event.price:
        header.append("Opłacone")
    header.extend(["Od", "Nazwa"])
    if any(i["companions"] for i in sorted_guests):
        header.append("Do")
    if all(i["left"] for i in sorted_guests):
        header.append("Feedback")

    return fh.Div(
        fh.Form(
            mui.DivHStacked(
                mu.Select(
                    "",
                    *[
                        fh.Option(r.display_name, value=r.user_id)
                        for r in Profile.get(
                            Profile.select(session["auth"])
                            .not_.in_("user_id", [g.user_id for g in guests])
                            .order("display_name")
                        )
                    ],
                    id="user_id",
                    placeholder="Dodaj Uczestnika",
                ),
                fh.Button(
                    "Dodaj", submit=False, hx_post=f"/tickets/attendance/{event_id}/add", cls="btn" + mu.ButtonT.accent
                ),
            ),
            mui.DivHStacked(
                f"Opłacono {len([i['paid'] for i in sorted_guests if i['paid']]) * event.price}",
                mui.Progress(
                    value=len([i["paid"] for i in sorted_guests if i["paid"]]),
                    max=len(sorted_guests) - 1,
                ),
                f"z kwoty {event.price * (len(sorted_guests) - 1)}",
            )
            if event.price
            else None,
        ),
        mui.TableFromDicts(
            header,
            [
                {
                    "Do": mu.Button(
                        mui.UkIcon("log-out"),
                        cls=mu.ButtonT.circle + mu.ButtonT.ghost + " space-x-2",
                        hx_post=f"/tickets/attendance/leave/{event_id}/{g['user_id']}",
                        hx_swap="outerHTML",
                        submit=True,
                        title="Opuszczono",
                    )
                    if g["left"] is None
                    else mui.DivCentered(g["left"])
                    if g["left"]
                    else None,
                    "Od": g["arrived"]
                    if g["companions"]
                    else mu.Button(
                        mu.icon_text("log-in", ""),
                        cls=mu.ButtonT.circle + mu.ButtonT.ghost + " space-x-2",
                        hx_post=f"/tickets/verify/{event_id}/{g['user_id']}",
                        hx_swap="outerHTML",
                        submit=True,
                        title="Dołączono",
                    )
                    if not g["companions"]
                    else "❌",
                    "Nazwa": (
                        fh.A(g["name"], href=f"/tickets/log_qr/{event_id}/{g['user_id']}"),
                        mui.Range(value=f"{g['start_at']},{g['end_at']}", disabled=True, label=None)
                        if all(i is not None for i in (g["start_at"], g["end_at"]))
                        else None,
                    ),
                    "Goście": mui.Steps(
                        mui.LiStep(
                            g["companions"],
                            cls=mui.StepT.accent
                            if g["companions"] == "Goście"
                            else mui.StepT.neutral
                            if g["left"]
                            else mui.StepT.success
                            if g["companions"]
                            else mui.StepT.error,
                            data_content=num - 2
                            if g["companions"] == "Goście"
                            else (num := num - (g["companions"] or 1))
                            if g["companions"]
                            else (missing := missing - 1),
                        )
                    ),
                    "Opłacone": (
                        g["paid"].astimezone(TIMEZONE).strftime("%m/%d %H:%M")
                        if g["paid"]
                        else mu.Button(
                            mui.UkIcon("credit-card"),
                            cls=mu.ButtonT.circle + mu.ButtonT.ghost + " space-x-2",
                            hx_post=f"/tickets/attendance/verify/payment/{event_id}/{g['user_id']}",
                            hx_swap="outerHTML",
                            submit=True,
                            title="Opłacono",
                        )
                    ),
                    "Feedback": g["feedback"],
                }
                for g in sorted_guests
            ],
        ),
    )
