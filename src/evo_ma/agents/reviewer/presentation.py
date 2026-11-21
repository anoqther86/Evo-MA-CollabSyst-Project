"""Distinguish standalone document-form requests from requirements for specific content."""
import re


_DOCUMENT = r"(?:brief|report|handoff|memo|notice|guide|summary|overview|bulletin|checklist|outline|table|list)"
_FORM = re.compile(rf"^(?:please )?(?:write|prepare|produce|draft|create|provide|submit|deliver) "
    rf"(?:an?|the) (?:[\w-]+ ){{0,4}}{_DOCUMENT}\b(?: for [^.;!?]+)?[.!]?$", re.I)
_FORMAT = re.compile(r"^(?:present|organize|format|arrange) (?:the |your )?(?:findings|answers?|report|results) "
                     r"(?:as|in|using) (?:an? )?(?:numbered |bulleted |markdown )?(?:list|table|checklist)[.!]?$", re.I)
_MIXED = re.compile(r"\b(?:and|with|include|including|contain\w*|describ\w*|explain\w*|"
                    r"list(?:s|ing)|identify\w*|compare\w*|whether|why|how|which|what|who|that|confirm\w*|certif\w*)\b", re.I)
META_ATTESTATION = re.compile(r"\b(?:does not|doesn't|never|fails? to)\s+(?:explicitly )?"
                   r"(?:state|say|mention|indicate|declare)\b.{0,120}\b(?:prepar|produc|draft|writ|creat|deliver)\w*", re.I)


def presentation_only(unit):
    text = unit["text"].strip()
    return bool(not _MIXED.search(text) and (_FORM.fullmatch(text) or _FORMAT.fullmatch(text)))
