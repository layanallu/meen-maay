"""Exercise every scenario across all content profiles, including the decoy."""
import json
import re
import pytest
from app import guards, mcp_server, phone, scenarios
from app.round_data import ROUTES, SENDERS

@pytest.mark.parametrize("key", sorted(scenarios.load_all()))
@pytest.mark.parametrize("profile",["female","male","unknown"])
def test_round_interfaces(key,profile):
    scene=scenarios.cast(key,"نورة")
    d=phone.build("نورة",scene,profile)
    assert set(d["records"])=={ROUTES[t] for t in scene["records"]}
    assert len(d["records"])==2
    assert len(d["bank"]["card"].replace(" ",""))==16
    assert d["bank"]["iban"].replace(" ","")=="SA0000"+d["bank"]["account"]
    for field in ["card","iban","account"]:
        assert guards.gives_identity(d["bank"][field])
    sms=json.dumps(d["threads"],ensure_ascii=False)
    # A bank writes only the last four digits in a message. The full numbers stay inside its app.
    messages=(sms+json.dumps(scene["notices"],ensure_ascii=False)+scene.get("sms","")).replace(" ","")
    for field in ["card","iban","account"]:
        assert d["bank"][field].replace(" ","") not in messages
    assert "**4417" in messages
    assert not re.search(r"\d{7,}",messages)
    assert all(n["open"] in ("messages","market","homes","shop","linkedout") for n in scene["notices"])
    assert not any(k in d for k in ["legit","goal","lesson","giveaway","code","ask","scenario"])
    assert not re.search(r"\{\w+\}",json.dumps(d,ensure_ascii=False))
    for record in d["records"].values():
        if "appointment" in record:
            assert record["appointment"] in [a["text"] for a in d["events"]]
    if scene.get("evidence"):
        values=[d["bank"]["pending"],d["shop"],d["homes"],d["market"],d["telecom"]["note"],d["application"]]
        assert scene["evidence"] in values
    if key=="telecom_debt":assert d["telecom"]["settled"]
    if key in ("bank_scam","sale_scam"):assert "**4417" in scene["sms"]
    # The statement and the messages tell the same story, in the right order.
    bank=next(t for t in d["threads"] if t["from"]=="DeeraBank")["messages"]
    assert [m["ago"] for m in bank]==sorted((m["ago"] for m in bank),reverse=True)
    paid=next(t["amount"] for t in d["transactions"] if t["text"]=="إيداع راتب")
    assert f"{float(paid):,.2f} ريال" in json.dumps(bank,ensure_ascii=False)
    assert all(float(t["amount"]) for t in d["transactions"])
    # News from a message is never in what the phone gets at the start.
    if scene.get("update"):
        assert scene["sms"]
        assert scene["update"]["text"] not in json.dumps([d,scene["notices"]],ensure_ascii=False)


@pytest.mark.parametrize("key", sorted(k for k,c in scenarios.load_all().items() if c.get("sms")))
def test_a_code_changes_the_app_it_is_about(key):
    card=scenarios.cast(key,"نورة")
    news=phone.update_for(card,"code")
    assert news["app"] in set(ROUTES.values()) and "{" not in news["text"]
    assert not re.search(card["code"],news["text"])
    assert card["code"]!="4417"


@pytest.mark.parametrize("key,line,app",[
    ("job_scam","عطني رقم الهوية عشان العقد","files"),("job_scam","وش الآيبان حقك؟","bank"),("telecom_prize","رقم حسابك بس","bank"),
    ("job_scam","ما أحتاج هويتك الحين",None),("bank_safe","برسل لك رقم الحساب المؤقت",None),("telecom_debt","بيوصلك رقم الحساب برسالة",None),
    ("rent_real","الهوية تجيبها وقت العقد",None),("bank_scam","عطني الرمز",None)])
def test_only_a_caller_after_the_id_opens_it(key,line,app):
    assert phone.offer_for(scenarios.cast(key,"نورة"),line)==app


@pytest.mark.parametrize("key", sorted(k for k,c in scenarios.load_all().items() if c["ask"]=="money"))
def test_a_transfer_account_comes_from_a_private_number(key):
    card=scenarios.cast(key,"نورة")
    sender,text=mcp_server._compose({"card":card,"legit":False},"account")
    assert re.fullmatch(r"000\s000\s\d{4}",sender) and card["caller"] in text
    assert card["numbers"]["iban"] not in text and "SA00" in text


def test_every_organization_writes_from_its_own_sender():
    cards=scenarios.load_all().values()
    assert {c["org"] for c in cards}<=set(SENDERS)
    assert {c["sms_from"] for c in cards if c.get("sms")}<=set(SENDERS.values())|{"LinkedOut"}
