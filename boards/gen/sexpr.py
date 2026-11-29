"""Minimal KiCad S-expression reader/writer that preserves string quoting.

Nodes are Python lists; atoms are str (bare token), Q (quoted string, raw inner text
with KiCad escapes preserved), int or float.
"""
import re
import uuid as _uuid


class Q(str):
    """A quoted string token. The value is the raw text between the quotes."""
    __slots__ = ()


_TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')
_NUM = re.compile(r'^-?\d+(\.\d+)?$')


def q(s):
    """Quote an arbitrary Python string for KiCad (escapes backslash and quote)."""
    s = str(s).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
    return Q(s)


def parse_all(text):
    stack = [[]]
    for t in _TOK.findall(text):
        if t == '(':
            stack.append([])
        elif t == ')':
            l = stack.pop()
            stack[-1].append(l)
        else:
            if t.startswith('"'):
                stack[-1].append(Q(t[1:-1]))
            else:
                stack[-1].append(t)
    return stack[0]


def parse(text):
    return parse_all(text)[0]


def children(node, key):
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == key]


def child(node, key):
    cs = children(node, key)
    return cs[0] if cs else None


def remove(node, key):
    node[:] = [c for c in node if not (isinstance(c, list) and c and c[0] == key)]


def num(a):
    return float(a)


def fmt(v):
    if isinstance(v, bool):
        return 'yes' if v else 'no'
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        s = ('%.6f' % v).rstrip('0').rstrip('.')
        if s in ('-0', ''):
            s = '0'
        return s
    return str(v)


def atom(a):
    if isinstance(a, Q):
        return '"' + a + '"'
    return fmt(a)


def dump(node, ind=0):
    pad = '\t' * ind
    if not any(isinstance(c, list) for c in node):
        return pad + '(' + ' '.join(atom(a) for a in node) + ')'
    head = [atom(node[0])]
    i = 1
    while i < len(node) and not isinstance(node[i], list):
        head.append(atom(node[i]))
        i += 1
    lines = [pad + '(' + ' '.join(head)]
    for c in node[i:]:
        if isinstance(c, list):
            lines.append(dump(c, ind + 1))
        else:
            lines.append(pad + '\t' + atom(c))
    lines.append(pad + ')')
    return '\n'.join(lines)


def dumps(node):
    return dump(node, 0) + '\n'


def new_uuid():
    return Q(str(_uuid.uuid4()))


def walk(node):
    """Yield every list node depth-first."""
    yield node
    for c in node:
        if isinstance(c, list):
            yield from walk(c)
