"""Recognize explicit command-line parse errors and repair documented option placement."""
import re


def parser_rejected(code, output):
    """Exit 2 alone also means ordinary application failure in many command-line tools."""
    if code!=2 or not re.search(r"(?im)^usage:",output):
        return False
    invalid_command=re.search(r"(?im)^.*?error:\s*argument [\w{}.,-]+: invalid choice: .*?\(choose from (.*?)\)",output)
    if invalid_command:
        choices=set(re.findall(r"""['"]([^'"]+)['"]""",invalid_command[1]))
        # argparse can print the subparser's named destination ("action") in this error.
        groups=[set(g.split(",")) for g in re.findall(r"\{([\w.,-]+)\}\s+\.\.\.",output)]
        return bool(choices and choices in groups)
    return bool(re.search(
        r"(?im)^.*?error:\s*(?:unrecognized arguments:|the following arguments are required:|"
        r"no such option:|unknown option\b|missing (?:argument|option|command)\b|"
        r"got unexpected extra argument\b|argument -[\w-]+: expected one argument\b|"
        r"argument [\w.-]+(?:/[-\w.]+)*: invalid (?:int|float|complex|Decimal) value: [^\r\n]+)",output))


def commands(help_text):
    groups=re.findall(r"\{([\w.-]+(?:,[\w.-]+)*)\}\s+\.\.\.",help_text.split("\n\n")[0])
    names={name for group in groups for name in group.split(",")}
    if match:=re.search(r"(?im)^commands:\s*\n((?:[ \t]+[^\n]+\n?)+)",help_text):
        names.update(re.findall(r"(?m)^\s+([\w.-]+)\b",match[1]))
    return names


def option_scope(argv, command, general, sub):
    """Move only a documented one-value or switch option owned uniquely by the opposite parser."""
    before,after=list(argv[:argv.index(command)]),list(argv[argv.index(command)+1:])
    def move(values, source_help, dest_help):
        keep=[]; transferred=[]; i=0
        while i<len(values):
            token=values[i]; flag=token.split("=",1)[0]; i+=1
            if not re.fullmatch(r"--?[\w-]+",flag):
                keep.append(token); continue
            literal=r"(?<![\w-])"+re.escape(flag)+r"(?![\w-])"
            # A child usage synopsis may include the root's global options before its name.
            # Consult option declarations, then only the local portion of the usage synopsis.
            if re.search(literal,source_help) or not re.search(literal,dest_help):
                keep.append(token); continue
            value_option=re.search(literal+r"(?:\s+|=)(?:[A-Z][A-Z0-9_-]*|<[^>]+>|\{[^}]+\})(?!\w)",dest_help)
            if value_option and "=" not in token:
                if i>=len(values) or values[i].startswith("-"):
                    keep.append(token); continue
                transferred.extend([token,values[i]]);i+=1
            else:
                transferred.append(token)
        return keep,transferred
    # Strip the child usage's inherited synopsis, keeping its own options list.
    local=sub.split("\n\n",1)[-1]
    root_before,move_down=move(before,general,local)
    sub_after,move_up=move(after,local,general)
    revised=[*root_before,*move_up,command,*move_down,*sub_after]
    return revised if revised!=argv else None
