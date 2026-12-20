"""Bound a Leader's short selections to passages actually opened in this release."""
from hashlib import sha256
import re


def spans(body):
    """Return offsets in the unmodified file, splitting long lines at word boundaries."""
    for line in re.finditer(r"[^\r\n]+", body):
        start, end = line.span()
        while start < end:
            limit = min(start + 360, end)
            if limit < end:
                breaks = list(re.finditer(r"\s+", body[start+180:limit]))
                if breaks:
                    limit = start + 180 + breaks[-1].start()
            text = body[start:limit]
            if re.search(r"\w", text):
                yield (start, limit)
            start = limit


class ReleaseReading:
    def __init__(self, sources, files, cases):
        self.books = {}
        self.windows = {}
        self.products = {}
        for index,(label,body) in enumerate(sources.items(),1):
            self.add(f"R{index}", label, body, label)
        for index,file in enumerate(files,1):
            name = file["name"]
            if name in cases:
                key = f"F{index}"
                self.products[key] = cases[name]["target"]
                self.add(key, name, file["text"], self.products[key] + ":" + file.get("sha256",""))
        self.width = max(2,min(14,56 // max(1,len(self.books))))

    def add(self, key, label, body, identity):
        stamp = sha256((identity+"\0"+body).encode()).hexdigest()[:9]
        offsets = list(spans(body))
        if not offsets and body.strip():
            offsets = [(0,min(len(body),360))]
        self.books[key] = (label,body,stamp,offsets)
        self.windows[key] = 0

    def page_count(self, key):
        count = len(self.books[key][3])
        return (count + self.width - 1) // self.width

    def open_page(self, document, page):
        if (not isinstance(document,str) or document not in self.books or type(page) is not int
                or not 1 <= page <= self.page_count(document) or self.windows[document] == page):
            raise ValueError("Select an available document and a different numbered page from its reading index.")
        self.windows[document] = page

    def view(self):
        displayed, choices = {}, {}
        for key,(label,body,stamp,offsets) in self.books.items():
            window, count = self.windows[key], len(offsets)
            if window:
                first = (window-1)*self.width
                selected = range(first,min(first+self.width,count))
            elif count <= self.width:
                selected = range(count)
            else:
                # Initial overview spans the document. Numbered pages are contiguous.
                selected = [round(i*(count-1)/(self.width-1)) for i in range(self.width)]
            passages = {}
            for i in selected:
                a,b = offsets[i]
                token = f"{key}.{stamp}.{i+1}"
                passages[token] = body[a:b]
                choices[token] = (key,label,body[a:b],a,b)
            displayed[key] = {"source":label,"page":window or "overview",
                              "pages":self.page_count(key),"passages":passages}
        return displayed,choices

    def schema(self, choices):
        requirements = [k for k,v in choices.items() if v[0] not in self.products]
        products = {}
        for doc in self.products:
            fields = {"request_passage":{"enum":requirements},
                      "product_passage":{"enum":[k for k,v in choices.items() if v[0] == doc]},
                      "disposition":{"enum":["usable_result","requested_status_or_finding"]},
                      "because":{"type":"string","minLength":1,"maxLength":1600}}
            products[doc] = {"type":"object","properties":fields,"required":list(fields),
                             "additionalProperties":False}
        return {"type":"object","properties":products,"required":list(products),"additionalProperties":False}

    def bind(self, decision, choices):
        if decision.get("decision") != "deliver" or not self.products:
            return decision
        checks = decision.get("checks")
        if not isinstance(checks,dict) or set(checks) != set(self.products):
            raise ValueError("For deliver, fill checks for every customer file: "+", ".join(self.products)+".")
        rows = []
        for doc,target in self.products.items():
            check = checks[doc]
            if not isinstance(check,dict):
                raise ValueError(f"Select a requester and a product passage for {doc}.")
            req,product = check.get("request_passage"),check.get("product_passage")
            if (not isinstance(req,str) or req not in choices or choices[req][0] in self.products
                    or not isinstance(product,str) or product not in choices or choices[product][0] != doc):
                allowed=[k for k,v in choices.items() if v[0]==doc]
                raise ValueError(f"For {doc} choose one displayed R passage and one displayed {doc} passage from this edition. "
                                 f"Copy product_passage exactly from {allowed}. Do not abbreviate its edition hash.")
            why = check.get("because")
            if (check.get("disposition") not in {"usable_result","requested_status_or_finding"}
                    or not isinstance(why,str) or not why.strip() or len(why)>1600):
                raise ValueError(f"Explain how the selected {doc} passage fulfills its request and select its disposition.")
            _,source,request_text,a,b = choices[req]
            _,_,product_text,x,y = choices[product]
            rows.append({"target":target,"basis":source,"requirement_quote":request_text,"product_quote":product_text,
                         "request_passage":req,"product_passage":product,"request_range":[a,b],"product_range":[x,y],
                         "disposition":check["disposition"],"why_it_fulfils_the_request":why})
        return {**decision,"purpose_proofs":rows}
