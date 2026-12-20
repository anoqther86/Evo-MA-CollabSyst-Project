"""Decode only a complete model decision; diagnostics never contain a model-supplied excerpt."""
import json
import re


class InvalidTeamJSON(ValueError):
    def __init__(self, kind, line=None, column=None):
        self.status = "invalid_model_json:" + kind
        if line is not None:
            self.status += f":L{line}:C{column}"
        super().__init__(self.status)


_FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(?P<body>.*)\r?\n```", re.I | re.S)
_ERRORS = {"Extra data":"extra_data", "Invalid \\escape":"bad_escape",
           "Expecting ',' delimiter":"missing_comma", "Expecting ':' delimiter":"missing_colon",
           "Expecting property name enclosed in double quotes":"invalid_property",
           "Expecting value":"expected_value"}


def decode(raw):
    if not isinstance(raw,str):
        raise InvalidTeamJSON("wrong_content_type")
    raw = raw.strip(" \t\r\n")
    if raw.startswith("```"):
        fence = _FENCE.fullmatch(raw)
        if fence is None:
            raise InvalidTeamJSON("invalid_fence")
        raw = fence["body"]

    def object_pairs(pairs):
        result = {}
        for key,value in pairs:
            if key in result:
                raise InvalidTeamJSON("duplicate_key")
            result[key] = value
        return result

    def reject_constant(_):
        raise InvalidTeamJSON("invalid_number")

    try:
        value = json.loads(raw,object_pairs_hook=object_pairs,parse_constant=reject_constant)
    except json.JSONDecodeError as exc:
        kind = _ERRORS.get(exc.msg, "syntax")
        if exc.msg.startswith("Unterminated string"):
            kind = "unterminated_string"
        elif exc.msg.startswith("Invalid control character"):
            kind = "control_character"
        raise InvalidTeamJSON(kind,exc.lineno,exc.colno) from None
    except RecursionError:
        raise InvalidTeamJSON("excessive_nesting") from None
    if not isinstance(value,dict):
        raise InvalidTeamJSON("top_level_not_object")
    return value
