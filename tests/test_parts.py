from redhanded import patch
from redhanded.agent import clip
from redhanded.pytest_runner import read_report

DIFF = """diff --git a/src/app.py b/src/app.py
index 1..2 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,3 +1,3 @@ def price(order):
-    return 1
+    return 2
@@ -9,2 +9,3 @@ class Cart:
+    size = 0
diff --git a/tests/test_app.py b/tests/test_app.py
index 1..2 100644
--- a/tests/test_app.py
+++ b/tests/test_app.py
@@ -1 +1 @@
-old
+new
diff --git a/try.py b/try.py
new file mode 100644
--- /dev/null
+++ b/try.py
@@ -0,0 +1 @@
+print(1)
"""


def test_a_diff_survives_being_taken_apart():
    files = patch.split(DIFF)
    assert [(f.path, len(f.hunks)) for f in files] == [("src/app.py", 2), ("tests/test_app.py", 1), ("try.py", 1)]
    assert patch.join(files) == DIFF


def test_tests_and_scratch_files_are_not_part_of_a_fix():
    assert [f.path for f in patch.split(patch.source_only(DIFF))] == ["src/app.py"]


def test_one_hunk_can_be_left_out():
    files = patch.split(patch.source_only(DIFF))
    smaller = patch.without_hunk(files, 0, 1)
    assert "return 2" in smaller and "size" not in smaller
    assert patch.without_hunk(files[:1], 0, 0).count("@@ -") == 1


def test_names_come_from_the_hunk_headers():
    assert patch.names_touched(patch.split(DIFF)) == ["price", "Cart"]


def test_test_files_are_recognised():
    assert patch.is_test("tests/helpers.py") and patch.is_test("a/test_b.py") and patch.is_test("a/b_test.py")
    assert not patch.is_test("src/latest.py") and not patch.is_test("src/contest_rules.py")


def test_a_report_tells_failures_from_errors():
    run = read_report("""<testsuites><testsuite>
      <testcase classname="t" name="good"/>
      <testcase classname="t" name="bad"><failure message="m">assert 1 == 2</failure></testcase>
      <testcase classname="t" name="broken"><error message="no fixture"/></testcase>
      <testcase classname="t" name="twice"/><testcase classname="t" name="twice"><error message="clean-up"/></testcase>
    </testsuite></testsuites>""")
    assert run.tests == {"t::good": "passed", "t::bad": "failed", "t::broken": "error", "t::twice": "error"}
    assert run.messages["t::bad"] == "assert 1 == 2"
    assert not run.all_passed


def test_an_unreadable_report_is_no_pass():
    assert not read_report("<testsuites>").all_passed
    assert not read_report("<testsuites/>").all_passed


def test_long_output_keeps_both_ends():
    short = clip("start" + "x" * 9000 + "end", 1000)
    assert short.startswith("start") and short.endswith("end") and len(short) < 1100
