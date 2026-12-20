"""Optional wire format. A matrix becomes an ordinary author proposal before validation."""
import csv
import io
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field

from .native_preflight import shape_issue

Cell=Annotated[str,Field(max_length=8192)]
Row=Annotated[list[Cell],Field(min_length=1,max_length=128)]


class SubmitTable(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    kind: Literal["submit_table"]
    name: str
    rows: list[Row]=Field(min_length=1,max_length=2048)
    summary: str=Field(min_length=1,max_length=800)


def offer(packet,schema,order,partial):
    if (order.capability!="produce" or not {"files.write","artifacts.export"}<=set(order.tools)
            or (len(order.outputs)>1 and not partial)):
        return []
    names=[n for n in order.outputs if n.lower().endswith((".csv",".tsv"))]
    if names:
        spec=SubmitTable.model_json_schema()
        spec["properties"]["name"]={"enum":names}
        schema["oneOf"].append(spec)
        packet["table_output"]={"names":names,"instruction":"Prefer kind=submit_table for a delimited file. "
            "Provide name, summary and rows as a rectangular JSON array of strings including headers. "
            "Keep literal punctuation in cells. The host quotes and round-trips the table before review."}
    return names


def materialize(raw,names):
    if not isinstance(raw,dict) or raw.get("kind")!="submit_table":
        return raw
    table=SubmitTable.model_validate(raw)
    if table.name not in names or not table.name.lower().endswith((".csv",".tsv")):
        raise ValueError("Select a commissioned delimited file.")
    width=len(table.rows[0])
    if any(len(r)!=width or not any(c.strip() for c in r) or any("\x00" in c for c in r) for r in table.rows):
        raise ValueError(f"Give {width} text cells in each nonempty row, without null characters.")
    sep="\t" if table.name.lower().endswith(".tsv") else ","
    output=io.StringIO(newline="")
    csv.writer(output,delimiter=sep,lineterminator="\r\n").writerows(table.rows)
    text=output.getvalue()
    if (len(text)>256000 or shape_issue(table.name,text)
            or list(csv.reader(io.StringIO(text,newline=""),delimiter=sep,strict=True))!=table.rows):
        raise ValueError("Table serialization did not preserve all cells. Use a smaller unambiguous table.")
    return {"kind":"submit","files":[{"name":table.name,"text":text}],"summary":table.summary}
