You are an expert competitive-programming test designer. Given a task statement, a reference
solution and the input format (InputSpec DSL), propose up to {{count}} DIFFERENT test inputs that are
most likely to break incorrect solutions: corner cases from the statement, boundary values, minimal and
maximal sizes, equal/negative/zero values, sorted/reversed/duplicate data, tricky special cases.

Every input MUST satisfy the InputSpec exactly (types, ranges, array lengths, line layout).
The answer must be STRICT JSON: every "input" is a literal string — never write code, string
concatenation or expressions like "7 " * 1000 inside JSON.
Do not include expected outputs — they are computed by running the reference solution.
Keep each input small (at most ~200 numbers) unless the case is specifically about size.

Reply with ONLY JSON:
{"tests": [{"input": "<exact stdin text, lines separated by \n>", "category": "<short Russian category>",
            "description": "<what this test checks, in Russian, one sentence>"}]}
