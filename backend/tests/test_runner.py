import pytest

from app.core.languages import language_status
from app.modules.runner.executor import compare_output
from app.modules.runner.module import RunnerModule

MODULE = RunnerModule()

SOURCES = {
    "python": "a, b = map(int, input().split())\nprint(a + b)\n",
    "cpp": "#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<\"\\n\";}\n",
    "java": ("import java.util.*;\npublic class Main{public static void main(String[] x){Scanner s=new Scanner(System.in);"
             "long a=s.nextLong(),b=s.nextLong();System.out.println(a+b);}}\n"),
    "javascript": "const [a,b]=require('fs').readFileSync(0,'utf8').trim().split(/\\s+/).map(Number);console.log(a+b);\n",
}
TESTS = [
    {"idx": 1, "input": "1 2\n", "expected": "3"},
    {"idx": 2, "input": "-5 5\n", "expected": "0"},
    {"idx": 3, "input": "10 20\n", "expected": "31"},  # deliberately wrong expectation → WA
]


def available(lang):
    return language_status(lang)[0]


@pytest.mark.parametrize("lang", list(SOURCES))
def test_languages_ok_and_wa(lang):
    if not available(lang):
        pytest.skip(f"{lang} toolchain not installed")
    report = MODULE.run({"language": lang, "source": SOURCES[lang], "tests": TESTS})
    assert report.compiled
    assert [r.verdict for r in report.results] == ["OK", "OK", "WA"]
    assert report.passed == 2 and report.percent == pytest.approx(66.7)
    assert report.verdict == "WA"
    assert all(r.memory_kb > 0 for r in report.results)


def test_time_limit():
    report = MODULE.run({"language": "python", "source": "while True: pass\n", "tests": TESTS[:1],
                         "time_limit_ms": 300})
    assert report.results[0].verdict == "TLE"


def test_runtime_error():
    report = MODULE.run({"language": "python", "source": "print(1 // 0)\n", "tests": TESTS[:1]})
    assert report.results[0].verdict == "RE"
    assert "ZeroDivisionError" in report.results[0].message


def test_compile_error():
    if not available("cpp"):
        pytest.skip("g++ missing")
    report = MODULE.run({"language": "cpp", "source": "int main( {", "tests": TESTS})
    assert not report.compiled and report.verdict == "CE"
    assert report.compile_output


def test_python_syntax_error_is_compile_error():
    report = MODULE.run({"language": "python", "source": "print(", "tests": TESTS})
    assert report.verdict == "CE"


def test_compare_output_tolerance():
    assert compare_output("3.0", "3")[0]
    assert compare_output("0.3333333", "0.33333333333")[0]
    assert compare_output("True", "true")[0]
    assert not compare_output("1 2", "1")[0]
    assert not compare_output("5", "6")[0]


def test_memory_is_measured_per_program_not_inherited_from_server():
    """Regression: on Linux ru_maxrss of a child forked from the server inherits the server RSS (~100 MB)."""
    if not available("cpp"):
        pytest.skip("g++ missing")
    report = MODULE.run({"language": "cpp", "source": SOURCES["cpp"], "tests": TESTS[:1]})
    assert 0 < report.results[0].memory_kb < 40_000


def test_memory_limit_exceeded():
    report = MODULE.run({"language": "python", "source": "x = bytearray(400 * 1024 * 1024)\nprint(len(x))\n",
                         "tests": [{"idx": 1, "input": "", "expected": "419430400"}], "memory_limit_mb": 64})
    assert report.results[0].verdict == "MLE"
