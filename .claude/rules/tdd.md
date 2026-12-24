---
paths:
  - "**/*.py"
---
# Test-driven development: which tests to write, where, and how many

Generalised from the first project's test rules (F-TEST-01 to F-TEST-09 in the factory philosophy). This file is the
contract. A test is code we keep forever. It earns its place by catching a break that no other test catches, for an
input something real can send. The order is this:
the code is written first, then the tests for the critical paths the design names (F-TEST-08, decision Q-42). The
coverage gate, the mutation diagnostic and the reviews judge whether the tests are enough, and whether any are too
many. This repository's runners: pytest. Its property-based tests use Hypothesis.

## The shape of the suite

| Layer | What it proves | Where | How many |
|---|---|---|---|
| 1. Golden runs | The whole run agrees with the reference answers | One end-to-end test | One per reference set |
| 2. Corpus tables | Each stage agrees with the references or the corpus, row by row | One parametrized test per stage and set | Rows come from the data folder, never typed by hand |
| 3. Port contracts | Every adapter of a port, the fake included, keeps the same promises | One suite per port | One test per promise, over every adapter |
| 4. Behaviour examples | A rule of the spec at a public boundary, on a hand-worked example | The module's test file | One test per rule; its variations are rows |
| 5. Properties | A law holds for every input: a round trip, an order, a bound, arithmetic | Beside the examples | One property per law |
| 6. Edge tables | An untrusted edge refuses or flags what it must, and never crashes | One table per edge | One row per failure class, plus one robustness property |

Most tests are layer 4. Layers 1 and 2 exist when the project has reference answers or a corpus, and they come first
because their expected values were made apart from this code (F-TEST-03). The suite's time is measured: the gate
prints it for the tests not marked `slow`, spread over the cores, and the pull request carries the line; no time fails
the gate.
Tests that start processes are marked `slow`, follow the same rules, and their time is logged in the pull request.

## Before writing a test: three questions

Answer them in the pull request's evidence, one line each. If any answer is "none", do not write the test.

1. **Which behaviour?** A rule someone relies on: a criterion of `specs/<issue>/PRODUCT.md`, a reference answer, a
   port's promise, or what a caller reads (the CLI, the next stage). Not a function, a branch or a field.
2. **Which input source?** Something real that can send this input: a customer's file, the model's answer, a file the
   owner edits, a command-line argument, an adapter's reply, an event. A state only our own code could build is not a
   source (rule 17).
3. **Which break, not yet caught?** The production change that makes this test fail, and why no existing test or row
   fails for it. If one would, extend that test with a row, or write nothing.

## The cycle

1. **Name the behaviour** in one sentence in the pull request's evidence, with the three answers.
2. **Write the code** the design asks for, and no more.
3. **Write the test**, at the cheapest place that can fail for the behaviour, in this order: an existing corpus table; a
   row in the table for the same rule; a new behaviour example at a public boundary; a property, for a law over many
   inputs. Never a private helper, never a constant on its own. Run it green and paste the summary line into the
   evidence. A test that cannot fail for the behaviour it names is deleted.
4. **Run the gate.** The whole suite runs before each commit (`python -m pytest -n 8 -q`), and the gate runs it again.
5. **Delete what is now covered.** When a row or property covers an earlier example, delete the example in the same
   commit and move its "why" into the row's id or the table's data.

## Rules that hold in every cycle

9. **Every critical path the design names has every line and branch covered** by the tests written with the code. The
   whole source has a floor of 75 percent of its lines and 75 percent of its branches; past that, code outside the
   named paths needs a test only where a rule above asks for one.
10. **Never edit a test to make it pass.** A test changes only when the behaviour it states changes, and the pull
    request says which behaviour changed and why. Deleting a test or changing a value an assertion expects needs a
    reason the check can find: name a criterion id (`S2-AC-003`) that is a heading of a `specs/<n>/PRODUCT.md`, or
    write `decision-log: YYYY-MM-DD, issue #N` for an entry of `docs/decision-log.md` on the base branch (merged there,
    even after you cut your branch), in the pull request description or in a commit message. A free-text reason, or an
    id that is not there, does not count.
11. **Expected values come from the spec, the reference answers or a hand calculation**, written as literals. A
    property states a law (a round trip, an order, a bound, two runs that must agree), never a copy of the code's
    arithmetic.
12. **Every bug gets a regression test** whose expected value is the right answer for the provoking input, and the
    provoking path joins the slice's critical paths (F-LEARN-06). A bug is a wrong result, a crash or a silent pass for
    an input from a real source (question 2). A report about an input no source can produce is a design question, not a
    test: make the state impossible (a type, a literal union, a frozen record, a schema at the edge) or guard it with
    an `InvariantError` (rule 17).
13. **Test at the boundary**: the module's public function, the port, the CLI. Never patch a private name, never
    assert on a mock, and mock only what is slow or external (the network, a model, the clock). A fake implements the
    whole port and passes the port's contract suite.
14. **One rule, one test.** Variations of one rule are rows of one table, one row per class of input the rule treats
    differently, with an id saying what the row adds. A table past about eight hand-written rows belongs in a data
    file or the corpus, or is a property.
15. **One edge table per untrusted edge**, with one row per failure class the edge must refuse or flag, and one
    property that any input gives the result or the edge's named error, never another exception. Validation declared
    in a schema is tested once per schema; a validator we wrote ourselves gets a row for each rule.
16. **Reference answers and the corpus are read from the data folder.** Never copy their values into a hand-built
    duplicate of the same case.
17. **Invariants of records only our own code builds are assertions, not behaviours.** They raise `InvariantError`,
    are not tested one by one, and are excluded from coverage by the one pattern in the coverage configuration. An
    invariant a person would state as a business rule is a behaviour: it raises the domain's named error and has its
    test.
18. **Never test** the framework, a library, a constant's value, a message's wording beyond the identifiers a person
    needs, or structure the type checker holds.
19. **Properties** cover arithmetic (dates, quantities, money), anything with an inverse, and ordering laws. A
    counterexample a property finds becomes an example on that property before the fix. The bench runs the property tests
    derandomized (`CI=true` in its environment, F-TEST-04), so a red run is reproducible.

## The mutation diagnostic: not a source of tests

20. **Off until the critical paths' coverage passes 90%.** The bench measures it (F-TEST-09, decision Q-26). From
    there, mutation testing runs on changed code and posts the survivors; it never fails the build.
21. **Give each survivor one disposition** in the pull request:
    - *equivalent*: no input can tell the mutant apart. No test.
    - *unproductive*: only a log line, a message's wording, a capacity or an `InvariantError` guard changes. No test.
    - *gap*: an input from a real source gives a different result. Add a row to that rule's table, or an example to
      its property. Write a new test function only when no table or property fits, and say why.
    - *dead*: no input reaches the code. Delete the code.
22. **Read the kill list the other way too.** A test that catches no mutant its file's other tests miss, and states no
    rule they do not, is a candidate to merge or delete (step 5).

## Coverage

23. **The gate**: every line and branch of the critical paths the slice's design names is covered (F-TEST-08,
    decision Q-43), and the whole source has at least 75 percent of its lines and 75 percent of its branches covered,
    each rounded down, with no ratchet (F-TEST-08, decision Q-60). The paths are listed under `## Critical paths` or
    `### Critical paths` in `specs/<n>/TECH.md` or in `parameters.critical_paths` of `.automated-kit.json`.
24. **The exclusions** are lines that can never run (`TYPE_CHECKING`, a script's `__main__` guard, exhaustiveness
    arms, a protocol's `...`) and `InvariantError` guards. `# pragma: no cover`, `skip` and `xfail` stay refused.
25. **A gap in a named path is code the slice did not test.** Delete it, or write the test for it with an input from a
    real source. Never write a test only to reach a line.

## Review findings

26. A reviewer's finding becomes a test only when it names a wrong result for an input from a real source, or a
    requirement of the spec that is not met. It goes in as a row of the table for that rule when one exists.
27. Hardening for inputs no source produces is answered by design (rule 12) or declined with a one-line reason. A
    "test gap" rated below 7 on the test analyzer's scale is optional: note it, do not build it. A reviewer's
    "surplus" or "merge" finding is done in the structural commit.

## What enforces this

- **Critical-path coverage** in the gate (`scripts/quality_report.py`), rule 23.
- **The suppression ban**: `# noqa`, `# type: ignore`, `eslint-disable`, `@ts-ignore`, `@ts-expect-error`, coverage
  ignores, `skip` and `xfail` are refused by the hook (`protect.py`).
- **The weakened-tests check** (`.github/scripts/weakened_tests.py`, a bench job, rule 10): fails a pull request
  that deletes a test or changes an expected literal without a cited criterion or decision-log entry that exists. It
  reads only the diff, and a changed test-runner configuration (`pytest.ini`, `conftest.py`, the pytest section of
  `pyproject.toml`, the Vitest and Playwright configuration) is a warning.
- **Reviews**: the AI review on the bench includes a test analysis that reports surplus as well as gaps.

## What the pull request records for each behaviour

The sentence and the three answers; where it is tested (table, row, example or property) and the test's name; the green
summary line. For a finished test file, once the mutation diagnostic is on: its survivors with their dispositions, and
the tests merged or deleted. The summary gives the test functions and rows per layer, and the suite's time.
