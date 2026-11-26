import pytest

from app.core.expr import LabelError, expr_to_text, parse_expression


@pytest.mark.parametrize("src,expected", [
    ("a + b * c", "a + b * c"),
    ("(a + b) * c", "(a + b) * c"),
    ("2 + 3 * 4", "2 + 3 * 4"),
    ("x > y + 1", "x > y + 1"),
    ("i <= n - 1", "i <= n - 1"),
    ("a - b - c", "a - b - c"),
    ("a - (b - c)", "a - (b - c)"),
    ("2 ** 3 ** 2", "2 ** 3 ** 2"),
    ("(2 ** 3) ** 2", "(2 ** 3) ** 2"),
    ("-x ** 2", "-x ** 2"),
    ("a = 1 или b = 2 и c = 3", "a = 1 или b = 2 и c = 3"),
    ("(a = 1 или b = 2) и c = 3", "(a = 1 или b = 2) и c = 3"),
    ("a mod 2 = 0", "a mod 2 = 0"),
    ("не a > b и c", "не (a > b) и c"),
])
def test_precedence_round_trip(src, expected):
    assert expr_to_text(parse_expression(src)) == expected


def test_precedence_structure():
    e = parse_expression("a + b * c")
    assert e.op == "+" and e.right.op == "*"
    e = parse_expression("x > y + 1")
    assert e.op == ">" and e.right.op == "+"
    e = parse_expression("2 ** 3 ** 2")
    assert e.op == "pow" and e.right.op == "pow"
    e = parse_expression("a - b - c")
    assert e.op == "-" and e.left.op == "-"


def test_comparison_chain_still_rejected():
    with pytest.raises(LabelError):
        parse_expression("a < b < c")
