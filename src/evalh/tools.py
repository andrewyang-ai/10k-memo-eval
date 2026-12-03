"""Condition B tools. A toolbox has access only to its assigned filing(s)."""
import ast
import math
import operator
import re
from collections import Counter
from time import monotonic

BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.Pow: operator.pow}
WORD = re.compile(r"[a-z0-9]+", re.I)


def calculator(expression):
    if not isinstance(expression, str) or len(expression) > 512:
        raise ValueError("Expected a short arithmetic expression")

    def compute(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = compute(node.operand)
            if isinstance(node.op, ast.USub):
                value = -value
        elif isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            left, right = compute(node.left), compute(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 16:
                raise ValueError("Exponent outside calculator range")
            value = BINARY[type(node.op)](left, right)
        else:
            raise ValueError("Unsupported arithmetic expression")
        if isinstance(value, complex) or abs(value) > 1e100 or not math.isfinite(value):
            raise ValueError("Result outside calculator range")
        return value

    try:
        tree = ast.parse(expression, mode="eval")
        if len(list(ast.walk(tree))) > 100:
            raise ValueError("Expression too complex")
        return compute(tree.body)
    except (ArithmeticError, SyntaxError) as error:
        raise ValueError("Invalid arithmetic expression") from error


class Toolbox:
    def __init__(self, documents):
        self.documents = {document.name: document for document in documents}
        self.log = []

    def search_document(self, doc, query, k=8):
        if not isinstance(query, str) or not query.strip() or len(query) > 512:
            raise ValueError("Expected a short search query")
        if type(k) is not int or not 1 <= k <= 20:
            raise ValueError("k must be between 1 and 20")
        terms = set(WORD.findall(query.lower()))
        hits = []
        for page, content in enumerate(self.documents[doc].pages, 1):
            counts = Counter(WORD.findall(content.lower()))
            matches = [term for term in terms if counts[term]]
            if matches:
                # Rank by distinct matched terms, then damped frequency.
                score = (len(matches), sum(math.log1p(counts[t]) for t in sorted(matches)))
                anchor = min(content.lower().find(t) for t in matches)
                start = max(0, anchor - 120)
                hits.append((score, page, content[start:start + 500]))
        hits.sort(key=lambda x: (-x[0][0], -x[0][1], x[1]))
        return [{"page": page, "snippet": snippet} for _, page, snippet in hits[:k]]

    def call(self, name, arguments):
        start = monotonic()
        entry = {"name": name, "arguments": arguments}
        try:
            if name == "calculator":
                result = calculator(**arguments)
            elif name == "search_document":
                result = self.search_document(**arguments)
            elif name == "read_page":
                result = self.documents[arguments["doc"]].read_page(arguments["page"])
            else:
                raise ValueError("Unknown tool")
        except (KeyError, TypeError, ValueError) as error:
            result = {"error": str(error)}
        entry.update(result=result, latency_ms=(monotonic() - start) * 1000)
        self.log.append(entry)
        return result
