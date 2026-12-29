"""WhatsApp: linking, chats from both sides, leads from new numbers, approved messages, and reminders that go by themselves."""
import hashlib
import hmac
import json
import time
from datetime import timedelta

import httpx
import pytest
from inproc import World, db

import daily_jobs
import wa_client
import wa_inbox
import wa_reminders
from dates import today_ist
from tests.fake_whatsapp import KEY, FakeWhatsApp, incoming, wrap

T = today_ist()
now = lambda: int(time.time())  # noqa: E731
ago = lambda n: (T - timedelta(days=n)).isoformat()  # noqa: E731
COLLS = ("company_profiles", "whatsapp_settings", "wa_chats", "wa_messages", "wa_contacts", "wa_templates", "due_calls", "notifications", "website_leads", "projects", "customer_credits", "vendors", "daily_jobs")
KUMAR, NEW = "919876543210", "919123456789"


@pytest.fixture(scope="module")
def w():
    with World("whatsapp") as world:
        world.empty()
        for c in COLLS:
            world.run(db[c].delete_many({}))
        world.fake = FakeWhatsApp()
        wa_client.TRANSPORT = httpx.ASGITransport(app=world.fake.app)
        yield world
        wa_client.TRANSPORT = None
        for c in COLLS:
            world.run(db[c].delete_many({}))


def bring(w, payload, want=200, **headers):
    key = w.run(db.whatsapp_settings.find_one({"_id": "main"}))["hook_key"]
    return w._send("post", f"/public/whatsapp/{key}", want=want, content=json.dumps(payload), headers={"content-type": "application/json", **headers})


def chats(w, **q):
    return {r["phone"]: r for r in w.get("/whatsapp/chats", **q)["rows"]}


def test_linking(w):
    assert w.get("/whatsapp/state") == {"on": False, "send": False, "unread": 0}
    w.post(f"/whatsapp/chats/{KUMAR}/send", {"text": "hello"}, want=409)
    w.put("/whatsapp/connection", {"partner": "360dialog"}, want=400)
    assert "isn’t accepted" in w.put("/whatsapp/connection", {"partner": "360dialog", "key": "wrong"}, want=400)["detail"]
    v = w.put("/whatsapp/connection", {"partner": "360dialog", "key": KEY, "number": "94430 00000"})
    assert v["on"] and v["number"] == "94430 00000" and w.fake.hooks[-1]["url"] == v["hook_url"] and "/api/public/whatsapp/" in v["hook_url"] and v["has_key"]
    kept = w.run(db.whatsapp_settings.find_one({"_id": "main"}))
    assert KEY not in json.dumps(kept, default=str) and KEY not in json.dumps(v)          # the key is never stored or shown in the open
    w._send("post", "/public/whatsapp/not-the-key", {"entry": []}, want=404)
    assert w.get("/whatsapp/state")["on"] is True


def test_a_new_number_becomes_a_lead(w):
    bring(w, incoming(NEW, "I want 5 kW solar for my home", "wamid.A1", now() - 20, "Ravi"))
    bring(w, incoming(NEW, "I want 5 kW solar for my home", "wamid.A1", now() - 20, "Ravi"))          # WhatsApp brings some things twice
    lead = w.run(db.website_leads.find_one({"phone": NEW[2:]}))
    assert lead["name"] == "Ravi" and lead["channel"] == "whatsapp" and lead["follow_up_on"] and w.run(db.website_leads.count_documents({})) == 1
    c = chats(w)[NEW]
    assert (c["name"], c["unread"], c["open"], c["what"], c["last_text"]) == ("Ravi", 1, True, "Lead, new", "I want 5 kW solar for my home")
    assert w.run(db.notifications.count_documents({"kind": "website_lead", "title": {"$regex": "New enquiry on WhatsApp: Ravi"}})) >= 1
    bring(w, incoming(NEW, "Are you there?", "wamid.A2", now() - 10))
    assert w.run(db.website_leads.count_documents({})) == 1 and chats(w)[NEW]["unread"] == 2 and w.get("/whatsapp/state")["unread"] == 1


def test_answering_here_and_on_the_phone(w):
    m = w.post(f"/whatsapp/chats/{NEW}/send", {"text": "Yes, tell us your EB bill"})
    assert m["status"] == "sent" and w.fake.sent[-1]["text"]["body"] == "Yes, tell us your EB bill" and w.fake.sent[-1]["to"] == NEW and chats(w)[NEW]["unread"] == 0
    lead = w.run(db.website_leads.find_one({"phone": NEW[2:]}))
    assert lead["status"] == "contacted" and lead["contact_count"] == 1 and lead["assigned_to"] and lead["needs_attention"] is False and [a["type"] for a in lead["activity"]].count("whatsapp") == 1
    st = lambda s, i=m["id"], **x: bring(w, wrap("messages", {"statuses": [{"id": i, "status": s, "timestamp": str(now()), "recipient_id": NEW, **x}]}))  # noqa: E731
    st("read"); st("delivered")          # they don't always come in order
    bring(w, incoming(NEW, "1800 units", "wamid.A3", now() + 2))
    bring(w, wrap("smb_message_echoes", {"message_echoes": [{"from": "919443000000", "to": NEW, "id": "wamid.E1", "timestamp": str(now() + 3), "type": "text", "text": {"body": "We will come tomorrow"}}]}))
    d = w.get(f"/whatsapp/chats/{NEW}")
    assert [(x["dir"], x["via"], x["text"]) for x in d["messages"]][-3:] == [("out", "erp", "Yes, tell us your EB bill"), ("in", "app", "1800 units"), ("out", "app", "We will come tomorrow")]
    assert next(x for x in d["messages"] if x["id"] == m["id"])["status"] == "read" and chats(w)[NEW]["unread"] == 0          # answered on the phone
    st("delivered", "wamid.E9")          # its "delivered" came in before the message itself
    bring(w, wrap("smb_message_echoes", {"message_echoes": [{"from": "919443000000", "to": NEW, "id": "wamid.E9", "timestamp": str(now() + 4), "type": "text", "text": {"body": "At 10"}}]}))
    last = w.get(f"/whatsapp/chats/{NEW}")["messages"][-1]
    assert last["text"] == "At 10" and last["status"] == "delivered"
    st("failed", m["id"], errors=[{"code": 131026, "title": "Message undeliverable"}])
    assert "isn’t on WhatsApp" in next(x for x in w.get(f"/whatsapp/chats/{NEW}")["messages"] if x["id"] == m["id"])["error"]


def test_known_people_make_no_lead(w):
    w.add("projects", customer={"name": "Kumar", "phone": "+91 98765 43210"}, reference_number="SCR-1", status="completed", price=1)
    w.add("vendors", name="Sun Distributors", phone="9000011111")
    bring(w, incoming(KUMAR, "Panel not working", "wamid.K1", now(), "K"))
    bring(w, incoming("919000011111", "Price list", "wamid.V1", now(), "Sun"))
    bring(w, incoming("447911123456", "Hello", "wamid.F1", now(), "Tom"))
    assert w.run(db.website_leads.count_documents({})) == 1
    c = chats(w)
    assert (c[KUMAR]["name"], c[KUMAR]["what"]) == ("Kumar", "Project SCR-1, completed") and c["919000011111"]["what"] == "Supplier" and c["447911123456"]["name"] == "Tom"
    assert list(chats(w, q="kum")) == [KUMAR] and list(chats(w, q="98765")) == [KUMAR]
    w.post(f"/whatsapp/chats/{KUMAR}/seen")
    assert w.fake.read[-1] == "wamid.K1" and chats(w)[KUMAR]["unread"] == 0
    assert w.post(f"/whatsapp/chats/{KUMAR}/lead")["what"] == "Lead, new" and w.post(f"/whatsapp/chats/{KUMAR}/lead", want=409)


def test_files(w):
    bring(w, incoming(KUMAR, "", "wamid.P1", now() + 5, type="image", image={"id": "88001", "mime_type": "image/jpeg", "caption": "This one"}))
    m = w.get(f"/whatsapp/chats/{KUMAR}")["messages"][-1]
    assert m["type"] == "image" and m["text"] == "This one"
    r = w._send("get", "/whatsapp/file", params={"id": "wamid.P1"})
    assert r.content.startswith(b"\xff\xd8\xff") and r.headers["content-type"] == "image/jpeg" and "sandbox" in r.headers["content-security-policy"]
    r = w._send("post", f"/whatsapp/chats/{KUMAR}/file", files={"file": ("Quote 12.pdf", b"%PDF-1.4 x", "application/pdf")}, data={"caption": "Your quotation"})
    assert r["file"]["name"] == "Quote 12.pdf" and w.fake.sent[-1]["document"] == {"id": "77001", "caption": "Your quotation", "filename": "Quote 12.pdf"}
    w._send("post", f"/whatsapp/chats/{KUMAR}/file", want=400, files={"file": ("x.exe", b"MZ", "application/x-msdownload")})


def test_old_chats_and_the_address_book(w):
    th = lambda *ms: {"id": "919555512345", "messages": list(ms)}  # noqa: E731
    old = [{"from": "919555512345", "id": "wamid.H1", "timestamp": "1760000000", "type": "text", "text": {"body": "Old question"}, "history_context": {"status": "READ"}},
           {"from": "919443000000", "to": "919555512345", "id": "wamid.H2", "timestamp": "1760000100", "type": "text", "text": {"body": "Old answer"}, "history_context": {"status": "DELIVERED"}}]
    bring(w, wrap("history", {"history": [{"metadata": {"phase": 0, "chunk_order": 1, "progress": 55}, "threads": [th(*old)]}]}))
    bring(w, wrap("smb_app_state_sync", {"state_sync": [{"type": "contact", "contact": {"full_name": "Selvi Amma", "phone_number": "919555512345"}, "action": "add"}]}))
    c = chats(w)["919555512345"]
    assert (c["name"], c["unread"], c["open"], c["last_text"]) == ("Selvi Amma", 0, False, "Old answer") and w.run(db.website_leads.count_documents({"phone": "9555512345"})) == 0
    d = w.get("/whatsapp/chats/919555512345")
    assert [m["dir"] for m in d["messages"]] == ["in", "out"] and d["messages"][1]["status"] == "delivered" and w.get("/whatsapp/connection")["history"] == {"state": "coming", "progress": 55}
    assert "24 hours" in w.post("/whatsapp/chats/919555512345/send", {"text": "hi"}, want=409)["detail"]
    bring(w, wrap("history", {"history": [{"errors": [{"code": 2593109, "title": "declined"}]}]}))
    assert w.get("/whatsapp/connection")["history"]["state"] == "declined"


def test_approved_messages(w):
    w.post("/whatsapp/chats/919555512345/send", {"template": "sensoper_please_reply", "params": ["Selvi", "your quotation"]}, want=409)
    v = w.post("/whatsapp/connection/approval")
    assert v["asked"] == 7 and {m["status"] for m in v["messages"]} <= {"submitted", "pending"} and w.post("/whatsapp/connection/approval")["asked"] == 0
    assert "Sensoper" in w.fake.templates[0]["components"][0]["text"] and "{co}" not in json.dumps(w.fake.templates)
    for t in w.fake.templates:          # WhatsApp's own rules
        words, n = t["components"][0]["text"], len(t["components"][0]["example"]["body_text"][0])
        assert not words.startswith("{{") and not words.endswith("}}") and "}} {{" not in words and all("{{%d}}" % (i + 1) in words for i in range(n)) and "{{%d}}" % (n + 1) not in words
    for m in wa_reminders.MESSAGES.values():
        assert not m["ta"].startswith("{{") and not m["ta"].endswith("}}") and "}} {{" not in m["ta"] and all("{{%d}}" % (i + 1) in m["ta"] for i in range(len(m["parts"]))) and len(m["example"]) == len(m["parts"])
    w.fake.approve()
    w.post("/whatsapp/connection/approval")
    assert len(w.get("/whatsapp/messages")["rows"]) == 7
    m = w.post("/whatsapp/chats/919555512345/send", {"template": "sensoper_please_reply", "params": ["Selvi", "your\nquotation"]})
    assert m["text"].startswith("Hello Selvi, this is Sensoper") and "your quotation" in m["text"] and w.fake.sent[-1]["template"]["components"][0]["parameters"][1]["text"] == "your quotation"
    w.post("/whatsapp/chats/919555512345/send", {"template": "sensoper_please_reply", "params": ["Selvi"]}, want=400)
    bring(w, wrap("message_template_status_update", {"event": "PAUSED", "message_template_name": "sensoper_please_reply", "message_template_language": "en", "reason": "Too many blocks"}))
    assert next(x for x in w.get("/whatsapp/connection")["messages"] if x["key"] == "talk")["status"] == "paused"


def due(w, name, phone, amount, days):
    return w.post("/credits", {"customer_name": name, "customer_phone": phone, "total_amount": amount, "bill_date": ago(days), "invoice_ref": f"B-{amount}"})["id"]


def test_payment_reminders(w):
    due(w, "Kumar", "9876543210", 30000, 60); due(w, "Selvi", "9555512345", 9000, 60); due(w, "Stopped", "9444400001", 500, 90); due(w, "Early", "9444400002", 700, 3); due(w, "Nophone", "", 800, 90); due(w, "Notonwa", "9444400003", 1100, 90)
    bring(w, incoming("919444400001", "STOP", "wamid.S1", now()))
    assert w.get("/whatsapp/chats/919444400001")["no_auto"]
    r = w.get("/whatsapp/reminders")
    kind = next(k for k in r["kinds"] if k["key"] == "due")
    assert not kind["on"] and kind["approved"] and sorted(x["name"] for x in kind["today"]) == ["Kumar", "Notonwa", "Selvi"]
    assert w.post("/whatsapp/reminders/send")["sent"] == 0          # nothing is switched on
    w.put("/whatsapp/reminders", {"auto": {"due": {"on": True, "every": 7, "most": 3}}})
    w.fake.fail["919444400003"] = 131026
    before = len(w.fake.sent)
    out = w.post("/whatsapp/reminders/send")
    assert out["sent"] == 2 and out["failed"] == [{"name": "Notonwa", "kind": "due", "why": wa_client.WORDS[131026]}] and len(w.fake.sent) == before + 2
    text = next(m["text"] for m in w.get(f"/whatsapp/chats/{KUMAR}")["messages"] if m["via"] == "auto")
    assert "₹30,000 is due for B-30000 since" in text
    rows = {x["name"]: x for x in w.get("/accounts/collect")["rows"]}
    assert rows["Kumar"]["last"]["said"] == "reminded" and rows["Kumar"]["last"]["by"].startswith("WhatsApp") and rows["Kumar"]["state"] == "later"
    assert w.post("/whatsapp/reminders/send")["sent"] == 0          # once is enough
    w.run(db.due_calls.delete_many({}))
    w.run(db.wa_messages.update_many({"auto": "due"}, {"$set": {"at": f"{ago(5)}T05:00:00+00:00"}}))
    assert w.post("/whatsapp/reminders/send")["sent"] == 0          # not within a week
    w.run(db.wa_messages.update_many({"auto": "due"}, {"$set": {"at": f"{ago(9)}T05:00:00+00:00"}}))
    assert "reminder 2 of 3" in next(k for k in w.get("/whatsapp/reminders")["kinds"] if k["key"] == "due")["today"][0]["why"]


def test_a_reminder_by_hand_shows_under_the_dues(w):
    w.run(db.due_calls.delete_many({}))
    key = next(r["key"] for r in w.get("/accounts/collect")["rows"] if r["name"] == "Kumar")
    w.post(f"/whatsapp/chats/{KUMAR}/send", {"text": "Please pay", "due_key": key})
    last = next(r for r in w.get("/accounts/collect")["rows"] if r["name"] == "Kumar")["last"]
    assert (last["said"], last["how"]) == ("reminded", "message") and last["next_on"] > T.isoformat()
    w.post(f"/whatsapp/chats/{NEW}/send", {"text": "Please pay", "due_key": key})          # somebody else's chat: nothing is noted for Kumar
    assert w.run(db.due_calls.count_documents({})) == 1
    w.run(db.due_calls.delete_many({}))


def test_a_promised_day_and_a_visit(w):
    key = next(r["key"] for r in w.get("/accounts/collect")["rows"] if r["name"] == "Selvi")
    w.post("/accounts/collect/said", {"key": key, "said": "promised", "promise_on": T.isoformat(), "promise_amount": 9000})
    w.run(db.due_calls.update_many({}, {"$set": {"day": ago(3), "at": f"{ago(3)}T05:00:00+00:00"}}))
    w.add("notifications", channel="outbox", audience="customer", status="pending", notify_at="2026-01-01T00:00:00+00:00", scheduled_date=(T + timedelta(days=1)).isoformat(), phone="9333300001", customer_name="Mani")
    p = w.run(wa_reminders.plan(db, ["promise", "visit"]))
    assert [(x["kind"], x["name"]) for x in p] == [("promise", "Selvi"), ("visit", "Mani")] and p[0]["params"][1:] == ["₹9,000", "today"]
    w.put("/whatsapp/reminders", {"auto": {"visit": {"on": True}, "due": {"on": False}}})
    assert w.post("/whatsapp/reminders/send")["sent"] == 1 and w.run(db.notifications.find_one({"customer_name": "Mani"}))["status"] == "sent"


def test_the_hour(w):
    ran = []
    async def job(): ran.append(1)
    async def early(): return "00:00"
    async def late(): return "24:00"
    async def never(): return None
    t = [("a", early, job), ("b", late, job), ("c", never, job)]
    assert w.run(daily_jobs.run_timed(db, t)) == ["a"] and w.run(daily_jobs.run_timed(db, t)) == [] and ran == [1]
    w.put("/whatsapp/reminders", {"hour": 11, "language": "ta"})
    assert w.run(wa_reminders.hour(db)) in ("11:00", None)
    assert next(m for m in w.get("/whatsapp/connection")["messages"] if m["key"] == "due")["status"] == "not_asked"          # the Tamil words are asked for on their own
    w.put("/whatsapp/reminders", {"language": "en"})


def test_thanks_for_a_website_enquiry(w):
    lead = lambda phone: w._send("post", "/public/leads", {"name": "Latha", "phone": phone, "kind": "home", "source": "quote", "consent": True})  # noqa: E731
    n = len(w.fake.sent)
    lead("9222200001")
    assert len(w.fake.sent) == n
    w.put("/whatsapp/reminders", {"auto": {"enquiry": {"on": True}}})
    lead("9222200002")
    assert len(w.fake.sent) == n + 1 and "solar for your home" in w.get("/whatsapp/chats/919222200002")["messages"][-1]["text"]


def test_who_may(w):
    staff, mgr = w.person("clerk"), w.person("mgr", role="manager")
    w.get("/whatsapp/chats", by=staff, want=403)
    assert w.get("/whatsapp/state", by=staff) == {"on": False, "send": False, "unread": 0}
    assert w.get("/whatsapp/chats", by=mgr)["rows"] and w.get("/whatsapp/connection", by=mgr, want=403) and w.put("/whatsapp/connection", {"partner": "360dialog", "key": KEY}, by=mgr, want=403)


def test_meta_directly(w):
    w.put("/whatsapp/connection", {"partner": "meta", "key": KEY}, want=400)
    w.put("/whatsapp/connection", {"partner": "meta", "key": KEY, "phone_number_id": "111", "waba_id": "222"}, want=400)          # the app secret is needed
    v = w.put("/whatsapp/connection", {"partner": "meta", "key": KEY, "phone_number_id": "111", "waba_id": "222", "app_secret": "made-up-secret"})
    assert v["name"] == "Sensoper Controls" and v["number"] == "94430 00000" and w.fake.hooks[-1] == {"override_callback_uri": v["hook_url"], "verify_token": v["verify_token"]}
    key = v["hook_url"].rsplit("/", 1)[-1]
    r = w._send("get", f"/public/whatsapp/{key}", params={"hub.mode": "subscribe", "hub.verify_token": v["verify_token"], "hub.challenge": "12345"})
    assert r.text == "12345"
    w._send("get", f"/public/whatsapp/{key}", want=403, params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"})
    p = incoming(KUMAR, "Signed", "wamid.M1", now() + 9)
    bring(w, p, want=403)
    bring(w, p, want=403, **{"x-hub-signature-256": "sha256=00"})
    bring(w, p, **{"x-hub-signature-256": "sha256=" + hmac.new(b"made-up-secret", json.dumps(p).encode(), hashlib.sha256).hexdigest()})
    assert w.get(f"/whatsapp/chats/{KUMAR}")["messages"][-1]["text"] == "Signed"
    w.post("/whatsapp/connection/old-chats")
    assert w.fake.asked == ["smb_app_state_sync", "history"]
    p = wrap("account_update", {"event": "PARTNER_REMOVED"})
    bring(w, p, **{"x-hub-signature-256": "sha256=" + hmac.new(b"made-up-secret", json.dumps(p).encode(), hashlib.sha256).hexdigest()})
    assert w.get("/whatsapp/state")["on"] is False and "unlinked" in w.get("/whatsapp/connection")["problem"]
    v = w.delete("/whatsapp/connection")
    assert not v["has_key"] and chats(w)          # the chats stay


def test_small_things():
    assert wa_inbox.number("098765 43210") == wa_inbox.number("+91 98765-43210") == KUMAR and wa_inbox.number("12") == "" and wa_inbox.nice_number(KUMAR) == "98765 43210"
    assert wa_inbox.content({"type": "location", "location": {"latitude": 1, "longitude": 2, "name": "Shop"}})["map"].endswith("1,2") and wa_inbox.content({"type": "interactive", "interactive": {"button_reply": {"title": "Yes"}}})["text"] == "Yes"
    assert wa_inbox.content({"type": "contacts", "contacts": [{"name": {"formatted_name": "Mani"}, "phones": [{"phone": "98"}]}]})["text"] == "Contact: Mani 98" and wa_inbox.content({"type": "unsupported"})["type"] == "other"


def test_an_ai_agent_asks_before_it_writes_to_anyone():
    import agent_rules
    full = {"access": "full", "manage_access": True}
    assert "WhatsApp message" in agent_rules.confirm_reason(f"/api/whatsapp/chats/{KUMAR}/send", "POST", {"text": "x"}) and "reminders" in agent_rules.confirm_reason("/api/whatsapp/reminders/send", "POST") and agent_rules.confirm_reason(f"/api/whatsapp/chats/{KUMAR}/seen", "POST") is None
    assert "admin" in agent_rules.refusal("/api/whatsapp/connection", "GET", full) and agent_rules.refusal("/api/whatsapp/chats", "GET", full) is None
