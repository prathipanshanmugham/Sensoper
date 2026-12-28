"""The company on the papers, the branches, and what someone who isn't signed in can see."""
import pytest
from httpx import ASGITransport, AsyncClient
from inproc import World, db

CO = {"company_name": "Test Solar", "address": "1 Main Road, Erode", "phone": "0424 222333", "email": "hello@example.com", "gst_number": "33ABCDE1234F1Z5", "pan_number": "ABCDE1234F", "state": "Tamil Nadu"}
BANK = {"account_name": "Test Solar", "account_number": "0011 2233 4455", "ifsc_code": "sbin0001234", "bank_name": "SBI", "upi_id": "test@sbi"}


@pytest.fixture(scope="module")
def w():
    with World("company") as world:
        world.empty()
        world.run(db.company_profiles.delete_many({}))
        world.run(db.locations.delete_many({}))
        yield world


def outside(w, path):
    async def go():
        import server
        async with AsyncClient(transport=ASGITransport(app=server.app), base_url="http://test") as c:
            return await c.get(f"/api{path}")
    return w.run(go())


def test_a_new_company_keeps_everything_and_is_used_at_once(w):
    cid = w.post("/company", {**CO, "bank_details": BANK, "founded_year": 2015, "certifications": ["MNRE"], "warranty_headline": "25 years", "financing_options": [{"title": "Loan", "description": "7%"}]})["id"]
    c = w.get("/company")[0]
    assert (c["id"], c["is_active"], c["founded_year"], c["certifications"], c["financing_options"]) == (cid, True, 2015, ["MNRE"], [{"title": "Loan", "description": "7%"}])   # these five were dropped
    assert (c["bank_details"]["account_number"], c["bank_details"]["ifsc_code"]) == ("001122334455", "SBIN0001234")
    for bank, why in (({**BANK, "ifsc_code": "ABCDE1234F"}, "IFSC"), ({**BANK, "account_number": "12AB"}, "digits"), ({**BANK, "upi_id": "9876543210"}, "UPI")):
        assert why in w.put(f"/company/{cid}", {"bank_details": bank}, want=400)["detail"]
    assert "GSTIN" in w.put(f"/company/{cid}", {"pan_number": "ZZZZZ1234F"}, want=400)["detail"]


def test_the_bank_account_is_not_for_everyone(w):
    r = outside(w, "/company/active")
    assert r.status_code == 200 and r.json()["company_name"] == "Test Solar"
    assert not {"bank_details", "pan_number", "gst_number"} & set(r.json())              # anybody could read the account number and the PAN
    assert w.get("/company/active")["bank_details"]["account_number"] == "001122334455"


def test_a_branch_with_its_own_company_bills_under_it(w):
    main = w.get("/company")[0]["id"]
    kochi = w.post("/locations", {"name": "Kochi", "district": "Ernakulam", "state": "Kerala"})["id"]
    own = w.post("/company", {**CO, "company_name": "Test Solar Kerala", "gst_number": "32ABCDE1234F1Z7", "state": "Kerala", "location_id": kochi})["id"]
    assert w.get("/company/active")["id"] == main and w.get("/company/active", location_id=kochi)["id"] == own          # it had to be the main one as well, so it was never used
    item = w.item("Panel", qty=20, cost=1000, gst=5)
    s = w.post("/sales", {"customer": {"name": "Kochi Buyer", "phone": "9876500044", "state": "Kerala"}, "location_id": kochi, "lines": [w.line(item, 1, 1200)], "payments": []})
    sale = w.get(f"/sales/{s['id']}")
    assert (sale["cgst"] > 0, sale["sgst"] > 0, sale.get("igst") or 0) == (True, True, 0)                                   # inside Kerala for the Kerala company
    w.delete(f"/company/{main}", want=400)
    w.put(f"/company/{own}", {"is_active": True})
    assert [c["id"] for c in w.get("/company") if c["is_active"]] == [own]
    w.put(f"/company/{main}", {"is_active": True})


def test_the_photo_page_does_not_run_what_a_customer_typed(w):
    pid = w.project(customer={"name": "<script>alert(1)</script>", "phone": "9876500045"}, site_images=["https://x.test/a.jpg\" onerror=\"alert(2)"])
    page = outside(w, f"/projects/{pid}/gallery").text
    assert "<script>" not in page and 'onerror="' not in page and "&lt;script&gt;" in page
    assert outside(w, "/projects/not-an-id/gallery").status_code == 404


def test_branches(w):
    b = w.post("/locations", {"name": "Karur", "district": "Karur", "latitude": "10.96", "longitude": "78.08"})
    assert b["latitude"] == 10.96
    assert "already" in w.post("/locations", {"name": "karur"}, want=400)["detail"] and w.post("/locations", {"name": " "}, want=400)
    assert "position" in w.put(f"/locations/{b['id']}", {"latitude": 777}, want=400)["detail"]
    w.person("clerk", "staff")
    uid = str(w.run(db.users.find_one({"role": "staff"}))["_id"])
    w.put(f"/users/{uid}/locations", {"location_ids": ["6b327e89d01d61bf24345a60"]}, want=400)
    assert w.put(f"/users/{uid}/locations", {"location_ids": [b["id"]]})["default_location_id"] == b["id"]                # the only one is their usual one
    assert "works at this branch" in w.delete(f"/locations/{b['id']}", want=400)["detail"]
    w.put(f"/users/{uid}/locations", {"location_ids": []})
    held = w.item("Cable", qty=5, cost=10, gst=18, location_id=b["id"])
    assert "in stock" in w.delete(f"/locations/{b['id']}", want=400)["detail"]
    w.run(db.inventory_items.update_one({"_id": __import__("bson").ObjectId(held)}, {"$set": {"quantity": 0}}))
    w.delete(f"/locations/{b['id']}")
    assert b["id"] not in [x["id"] for x in w.get("/locations")]


def test_a_lead_can_come_from_a_hoarding(w):
    meta = w.get("/crm/meta")
    assert "hoardings" in [c["key"] for c in meta["channels"]]
