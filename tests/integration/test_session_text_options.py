import pytest

from evo_ma.cli import build_parser


@pytest.mark.parametrize(("command","args","option","attribute"), [
    ("private",["--agent","reed","--message","An amendment."],"--work-change","work_change"),
    ("reply",["--request-id","r1"],"--explain","explain"),
    ("review-delivery",["--decision","revise","--run-id","t1","--delivery-id","d1"],"--feedback","feedback"),
])
def test_text_files_match_literals_in_the_public_cli(tmp_path,command,args,option,attribute):
    parser = build_parser()
    stem = ["team",command,"--session","a",*args]
    body = '--help ü 李\r\nI said "A".'
    text = tmp_path/"quoted and private.txt"
    text.write_bytes(body.encode())
    parsed = parser.parse_args([*stem,option+"-file",str(text)])
    inline = parser.parse_args([*stem,option+"="+body])
    assert getattr(parsed,attribute) == getattr(inline,attribute) == body
    with pytest.raises(SystemExit):
        parser.parse_args([*stem,option+"=more",option+"-file",str(text)])
