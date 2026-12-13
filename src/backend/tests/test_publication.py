"""Exercise the public surfaces with records that must stay private."""

from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from tests.test_event import _make_user, _reset_event
from tests.test_submissions import _headers, _make_participant, _make_project


async def test_new_page_links_survive_renames_and_obey_visibility(tmp_path):
    from app.main import create_app

    app = create_app()
    app.state.static_dir = tmp_path
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "index.html").write_text("page shell")
    keeper = _headers(_make_user("admin"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        body = {"title": "The Règles of Play", "content": "Content", "visible": True}
        created = await client.post("/api/pages", headers=keeper, json=body)
        assert created.status_code == 201
        slug = created.json()["slug"]
        assert slug == "regles-of-play"
        extra = await client.post("/api/pages", headers=keeper, json=body)
        assert extra.json()["slug"] != slug
        url = f"/pages/{slug}/"
        api = f"/api/pages/{slug}"
        by_id = "/api/pages/" + created.json()["id"]
        assert (await client.get(url)).text == "page shell"
        renamed = await client.patch(by_id, headers=keeper, json={"title": "Other name"})
        assert renamed.json()["slug"] == slug
        assert (await client.get(api)).json()["title"] == "Other name"
        assert (await client.get(url)).status_code == 200
        assert (await client.get("/pages/no-such-page/")).status_code == 404
        assert (await client.patch(by_id, headers=keeper, json={"visible": False})).is_success
        for path in (url, api, by_id):
            assert (await client.get(path)).status_code == 404
        assert (await client.get(by_id, headers=keeper)).status_code == 200
        assert (await client.get("/pages/index.html/")).status_code == 404


async def test_public_outputs_exclude_declined_profiles_private_work_and_audit(client):
    from app.database import SessionLocal
    from app.models.participant import Participant
    from app.models.participant_member import ParticipantMember
    from app.models.project import Project
    from app.models.user import User
    from app.services import export_bundle, static_site
    from app.services.audit import log_action

    _reset_event("OPEN")
    keeper = _headers(_make_user("admin"))
    token, pid = _make_participant()
    owner = _headers(token)
    project = _make_project(pid)
    unique = uuid4().hex
    private_name = f"not-public-{unique}"
    private_email = f"organizer-{unique}@test.example"
    private_draft = f"private-draft-{unique}"
    private_note = f"private-verdict-{unique}"
    private_payload = f"private-data-{unique}"
    private_page = f"private-prose-{unique}"
    with SessionLocal() as db:
        db.get(Project, project).title = "Visible <project>"
        db.get(Participant, pid).display_name = private_name
        db.get(Participant, pid).affiliation = private_email
        membership = db.query(ParticipantMember).filter_by(participant_id=pid).one()
        user = db.get(User, membership.user_id)
        user.display_name = private_name
        log_action(
            db,
            "event.transition",
            actor_id=user.id,
            target_type="event",
            target_id="test-event",
            metadata={"by": private_email, "reason": private_note},
        )
        db.commit()
    assert (
        await client.post(
            "/api/teams", headers=owner, json={"display_name": "Public crew " + unique}
        )
    ).is_success
    hidden = await client.post(
        "/api/pages",
        headers=keeper,
        json={"title": private_page, "content": private_page, "visible": False},
    )
    assert hidden.status_code == 201
    data = {"project_id": project, "participant_id": pid, "title": private_draft}
    draft = await client.post("/api/submissions", headers=owner, json=data)
    draft_path = "/api/submissions/" + draft.json()["id"]
    data.update(title="Visible result", payload_json=f'{{"private":"{private_payload}"}}')
    final = await client.post("/api/submissions", headers=owner, json=data)
    final_path = "/api/submissions/" + final.json()["id"]
    assert (await client.patch(final_path, headers=owner, json={"status": "final"})).is_success
    scored = await client.post(
        final_path + "/scores",
        headers=keeper,
        json={"score_value": 41, "notes": private_note},
    )
    assert scored.status_code == 201 and scored.json()["notes"] == private_note
    private = (
        private_name,
        private_email,
        private_draft,
        private_note,
        private_payload,
        private_page,
    )
    for path in (
        "/api/participants?per_page=100",
        f"/api/participants/{pid}",
        "/api/teams",
        "/api/leaderboard",
        "/api/log?limit=200",
        "/api/submissions",
        final_path,
        final_path + "/score",
        final_path + "/scores",
        "/api/pages?visible_only=false",
        "/api/export/showcase.json",
        "/api/export/showcase.html",
    ):
        res = await client.get(path)
        assert res.is_success, path
        assert not any(marker in res.text for marker in private), path
        if path.endswith(("/score", "/scores")):
            assert "@" not in res.text
    for path in (draft_path, draft_path + "/score", draft_path + "/scores"):
        assert (await client.get(path)).status_code == 404
        assert (await client.get(path, headers=owner)).status_code == 200
    assert (await client.get(final_path, headers=keeper)).json()["payload_json"] == data[
        "payload_json"
    ]
    assert (await client.get(final_path)).json()["title"] == "Visible result"
    assert (await client.get(final_path + "/score")).json()["score_value"] == 41
    assert (await client.get("/api/pages", headers=keeper)).text.find(private_page) >= 0
    with SessionLocal() as db:
        public = export_bundle.bundle_files(db, export_bundle.RedactionConfig())
        archive = static_site.generate(db)
        for name, content in {**public, **archive}.items():
            assert not any(marker.encode() in content for marker in private), name
        assert b"Visible result" in public["submissions.json"]
        assert b"Visible &lt;project&gt;" in archive["leaderboard.html"]
        internal = export_bundle.bundle_files(db, export_bundle.RedactionConfig(mode="private"))
        assert private_payload.encode() in internal["submissions.json"]
        assert private_email.encode() in internal["audit_log.json"]

    consent = await client.patch(
        "/api/me/publication", headers=owner, json={"publish_profile": True}
    )
    assert consent.status_code == 200
    assert (await client.get(f"/api/participants/{pid}")).json()["display_name"] == private_name
    revoked = await client.patch(
        "/api/me/publication", headers=owner, json={"publish_profile": False}
    )
    assert revoked.status_code == 200
    assert private_name not in (await client.get("/api/export/showcase.json")).text


async def test_portrait_consent_controls_an_existing_url_and_strips_metadata(client):
    import io

    from PIL import Image

    token, pid = _make_participant()
    owner = _headers(token)
    png = io.BytesIO()
    meta = Image.Exif()
    meta[0x013B] = "Private description"
    Image.new("RGB", (20, 20), "steelblue").save(png, "PNG", exif=meta)
    receipt = await client.post(
        "/api/me/portrait",
        headers=owner,
        files={"file": ("face.png", png.getvalue(), "image/png")},
        data={"effect": "none"},
    )
    assert receipt.status_code == 200
    url = receipt.json()["portrait"]["url"]
    assert (await client.get(url)).status_code == 404
    saved = await client.get(url, headers=owner)
    assert saved.status_code == 200
    assert not Image.open(io.BytesIO(saved.content)).getexif()
    for enabled in (True, False):
        changed = await client.patch(
            "/api/me/publication",
            headers=owner,
            json={"publish_portrait": enabled},
        )
        assert changed.status_code == 200
        assert (await client.get(url)).status_code == (200 if enabled else 404)
        info = (await client.get(f"/api/participants/{pid}")).json()
        assert info["image"] == (url if enabled else None)
        assert info["display_name"].startswith("Participant ")
        assert (await client.get(url, headers=owner)).headers[
            "cache-control"
        ] == "private, no-store"
