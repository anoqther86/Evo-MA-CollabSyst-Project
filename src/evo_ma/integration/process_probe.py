"""Trusted wrapper launched only in the isolated execution service."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def state(folder):
    """Bound the diagnostic to small local JSON stores. Never follow links or read devices."""
    from hashlib import sha256
    import os
    import stat
    found={}
    try:
        for n,p in enumerate(folder.iterdir()):
            if n>=128:
                return None
            if p.suffix.lower()!=".json":
                continue
            info=p.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size>262144:
                return None
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as src:
                found[p.name]=sha256(src.read(262145)).hexdigest()
    except OSError:
        return None
    return found


def probe(root):
    request=json.loads((root/"plan.json").read_bytes())
    folder=root/"app"
    entry=folder/request["entry"]
    rows=[]
    for i,args in enumerate(request["steps"],1):
        # CLI arguments go directly to Python's script, never a shell or interpreter flags.
        with tempfile.TemporaryFile() as output:
            before=state(folder)
            lines=request.get("stdin_lines")
            # Scripted menu answers are data for the same pinned process, never shell text.
            feed=("\n".join(lines[i-1])+"\n").encode() if lines and lines[i-1] else b""
            result=subprocess.run([sys.executable,"-B",str(entry),*args],cwd=folder,
                input=feed,stdout=output,stderr=subprocess.STDOUT,timeout=4)
            size=output.tell()
            # Leave room for JSON quoting and all six receipts inside the runner's limit.
            after=state(folder)
            output.seek(0)
            data=output.read(3200).decode("utf8","replace")
            clipped=size>3200
            while len(json.dumps(data))>4500:
                data=data[:len(data)*3//4]
                clipped=True
            rows.append(dict(index=i,exit=result.returncode,output=data,truncated=clipped,
                             state_changed=None if None in (before,after) else before!=after))
    return rows


if __name__=="__main__":
    print(json.dumps(probe(Path(__file__).resolve().parent)))
