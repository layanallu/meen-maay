"""Public records for the simulated apps. Never send scenario keys or verdicts to the client."""
import random
from datetime import date, timedelta

ROUTES = {"bank":"bank", "job":"linkedout", "delivery":"shop", "sale":"market", "rent":"homes", "telecom":"telecom"}
# The sender name each organization uses, so all its messages stay in one conversation
SENDERS = {"بنك الديرة":"DeeraBank", "وصل للاتصالات":"WASL", "متجر هبّة":"HABBA", "طرد إكسبرس":"TardExp", "دار سكن":"DarSakan",
           "سوق الحي":"SouqAlHay", "شركة أفق المدى":"UfuqAlMada"}
TAIL = "4417"
SUBJECTS = {"bank":"الحساب الجاري", "job":"طلب التوظيف", "delivery":"متابعة الشحنة", "sale":"إعلاني", "rent":"طلب الاستئجار", "telecom":"خدمات الخط"}


def numbers(tail=TAIL):
    # Deliberately unusable: 00 IBAN check digits,
    # and a card with a deliberately incorrect check digit.
    account = "10" + str(random.randrange(10**11, 10**12)) + tail
    raw = "0000" + str(random.randrange(10**7, 10**8)) + tail
    for i in range(10):
        card = raw[:11] + str(i) + raw[12:]
        total = sum(sum(divmod(int(d)*2,10)) if j%2==0 else int(d) for j,d in enumerate(card))
        if total%10:
            break
    def grouped(value):
        return " ".join(value[i:i+4] for i in range(0,len(value),4))
    return {"account":account, "iban":grouped("SA0000"+account), "card":grouped(card),
            # What a bank writes in a message: the last four digits only. The marks keep the stars on the left.
            "masked":f"\u2066**{tail}\u2069"}


def records(card, data):
    """Render the two independently cast records, including the unrelated notification."""
    result = {}
    for topic, slots in card.get("records", {}).items():
        target = ROUTES[topic]
        title = SUBJECTS[topic]
        fields = {
            "job": [("المنشأة","أفق المدى"),("الوظيفة",slots.get("role"))],
            "sale": [("المنتج",slots.get("listing")),("السعر",slots.get("price","")+" ر.س")],
            "rent": [("الموقع",slots.get("district")),("الإيجار الشهري",slots.get("rent","")+" ر.س")],
            "delivery": [("المنتج",slots.get("item")),("التوصيل","إلى المنزل")],
            "bank": [("الحساب",data["bank"]["masked"]),("شراء · عنوان القهوة",slots.get("small","")+" ر.س")],
            "telecom":[("الباقة",data["telecom"]["plan"]),("خطوط مسجلة","1")],
        }[topic]
        result[target] = {"title":title,"fields":fields}
    cid = card.get("id")
    # Public account facts only. Private caller statements are not evidence.
    if cid == "bank_real":
        first = date.today().replace(day=1)
        end = (first+timedelta(days=62)).replace(day=1)-timedelta(days=1)
        data["bank"]["expiry"] = end.strftime("%m/%y")
    if cid == "telecom_debt":
        data["telecom"]["settled"] = True
    if cid == "telecom_real":
        data["telecom"]["bonus"] = data["telecom"]["total"]
    if cid == "delivery_refund":
        data["transactions"].insert(0, {"text":"متجر هبّة", "amount":"-189.00","ago":420})
        data["transactions"].sort(key=lambda r:r["ago"])
    events = {
        "telecom_outage": (1,"2:00 – 4:00 م","وصل · صيانة الشبكة"),
        "telecom_visit": (1,"بانتظار تحديد الوقت","وصل · تركيب الفايبر"),
        "rent_visit": (1,"5:00 م","معاينة شقة · "+card.get("records",{}).get("rent",{}).get("district","")),
        "sale_late": (0,"المغرب","معاينة "+card.get("records",{}).get("sale",{}).get("listing","")),
    }
    if cid == "job_move":
        day = card["records"]["job"]["day1"]
        names = ["الاثنين","الثلاثاء","الأربعاء","الخميس","الجمعة","السبت","الأحد"]
        delta = (names.index(day)-date.today().weekday())%7
        events[cid]=(delta if delta>=2 else delta+7,"4:00 م","مقابلة · أفق المدى")
    if cid in events:
        when,at,title=events[cid]
        data["events"].append({"in":when,"at":at,"text":title})
        data["events"].sort(key=lambda e:e["in"])
        result[ROUTES[card["topic"]]]["appointment"]=title
    if "linkedout" in result:
        data["mail"].insert(0, {"from":"أفق المدى", "text":"طلب التوظيف · "+card["records"]["job"]["role"],
            "ago":27,"body":data["application"]})
    data["records"]=result
    return data
