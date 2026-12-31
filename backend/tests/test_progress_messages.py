"""Every progress, task or error message the server can send needs a Vietnamese and an English text.

The server keeps sending the Chinese message, because the client and stored tasks rely on it.
frontend/src/i18n/progress.ts translates it when it is shown, using progress.json. This test
reads the messages from the source tree, so a new message without a translation fails here.
It needs only the standard library: python -m unittest backend.tests.test_progress_messages
"""
import ast
import json
import re
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "backend" / "app"
CATALOG = ROOT / "frontend" / "src" / "i18n" / "progress.json"
HAN = re.compile("[\u4e00-\u9fff]")
PLACEHOLDER = re.compile(r"\{(\d+)\}")

STAGES = {"start", "loading", "preparing", "generating", "parsing", "saving", "complete",
          "warning", "retry", "error", "analyzing"}
SENDERS = {"send_progress", "send_error", "progress_callback", "_set_task_state", "_update_task", "_notify",
           "WizardProgressTracker", "TaskProgressTracker", "BackgroundTask", "StageConfig", "MCPTestResult", "BookImportWarning"}
FIELDS = {"message", "status_message", "error_message", "step_label", "error", "reason", "suggestions"}
NAMES = {"msg", "messages", "status_message", "retry_suffix", "error_msg", "batch_error_message", "last_error",
         "error_reason"}
# Lists of problems a check reports: errors.append("...") or suggestions = ["..."].
PROBLEMS = {"errors", "warnings", "suggestions"}
# Functions whose result is inserted into a message.
LABELS = {"_get_extract_mode_label", "validate_options_response", "check_prerequisites", "check_previous_analysis_ready"}
TRACKER_FILES = {"utils/sse_response.py", "services/background_task_service.py"}


def template(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        text, count = "", 0
        for part in node.values:
            if isinstance(part, ast.Constant):
                text += part.value
            else:
                text += "{%d}" % count
                count += 1
        return text
    return None


def texts(node):
    """Whole messages an expression can produce, not the pieces of an f-string."""
    text = template(node)
    if text is not None:
        return [text] if HAN.search(text) else []
    if isinstance(node, ast.BoolOp):
        parts = node.values
    elif isinstance(node, ast.IfExp):
        parts = [node.body, node.orelse]
    elif isinstance(node, (ast.List, ast.Tuple)):
        parts = node.elts
    elif isinstance(node, ast.Dict):
        parts = node.values
    elif isinstance(node, ast.Subscript):
        parts = [node.value]
    else:
        parts = []
    return [text for part in parts for text in texts(part)]


def joined(first, second):
    """The template of `first + second`, with the placeholders of the second part renumbered."""
    offset = len(PLACEHOLDER.findall(first))
    return first + PLACEHOLDER.sub(lambda match: "{%d}" % (int(match[1]) + offset), second)


def messages():
    found = defaultdict(list)
    for file in sorted(APP.rglob("*.py")):
        name = file.relative_to(APP).as_posix()

        def add(node):
            for text in texts(node):
                found[text].append(f"{name}:{node.lineno}")

        assigned = defaultdict(list)
        appended = []
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                method = isinstance(node.func, ast.Attribute)
                called = node.func.attr if method else getattr(node.func, "id", "")
                owner = ast.unparse(node.func.value) if method else ""
                staged = called in STAGES and ("tracker" in owner.lower() or owner == "self" and name in TRACKER_FILES)
                failed = any(item.arg == "success" and getattr(item.value, "value", None) is False for item in node.keywords)
                if staged or failed or called in SENDERS or called == "_StepFailure":
                    for argument in node.args:
                        add(argument)
                    for keyword in node.keywords:
                        if keyword.arg in FIELDS:
                            add(keyword.value)
                elif called == "HTTPException":
                    for argument in node.args[1:2] + [item.value for item in node.keywords if item.arg == "detail"]:
                        add(argument)
                elif called == "append" and owner.split(".")[-1] in PROBLEMS:
                    add(node.args[0])
            elif isinstance(node, ast.Dict):
                fields = {key.value: value for key, value in zip(node.keys, node.values) if isinstance(key, ast.Constant)}
                succeeded = getattr(fields.get("success"), "value", None) is True
                if {"type", "stage", "supported"} & set(fields) or "success" in fields and not succeeded:
                    for field in ("message", "error"):
                        if field in fields:
                            add(fields[field])
                for field in ("detail", "error", "suggestions"):
                    if field in fields and not isinstance(fields[field], ast.Dict):
                        add(fields[field])
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Attribute) and target.attr in ("status_message", "error_message"):
                        add(node.value)
                    elif isinstance(target, ast.Subscript) and getattr(target.slice, "value", "") in PROBLEMS:
                        add(node.value)
                    elif isinstance(target, ast.Name) and target.id in PROBLEMS:
                        add(node.value)
                    elif isinstance(target, ast.Name) and target.id in NAMES:
                        add(node.value)
                        assigned[target.id].append((node.lineno, texts(node.value)))
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id in NAMES:
                appended.append(node)
            elif isinstance(node, ast.arguments):
                for argument, default in zip(reversed(node.args), reversed(node.defaults)):
                    if argument.arg in ("task_name", "reason"):
                        add(default)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in LABELS:
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Return) and inner.value:
                        add(inner.value)
            elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
                # A route or a task passes the text of an exception on as its own error.
                if getattr(node.exc.func, "id", "") != "HTTPException":
                    add(node.exc.args[0])
        for node in appended:
            earlier = [item for item in assigned[node.target.id] if item[0] < node.lineno]
            for text in max(earlier)[1] if earlier else []:
                found[joined(text, template(node.value) or "{0}")].append(f"{name}:{node.lineno}")
    return found


class ProgressMessageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        cls.messages = messages()

    def test_every_server_message_is_translated(self):
        missing = {text: places[0] for text, places in self.messages.items() if text not in self.catalog}
        self.assertEqual(missing, {}, "add these to frontend/src/i18n/progress.json")

    def test_the_reader_still_finds_the_known_channels(self):
        """Guards the test itself: a renamed helper must not empty the list unnoticed."""
        self.assertGreater(len(self.messages), 300)
        for known in ("正在创作中... 已生成 {0} 字", "生成{0}中... ({1}字符){2}", "🌍 正在生成世界观...",
                      "失败: {0}", "排队中，前方还有 {0} 个任务等待...", "世界观生成", "末{0}章"):
            self.assertIn(known, self.messages)

    def test_translations_keep_the_values_and_leave_no_chinese(self):
        for source, entry in self.catalog.items():
            self.assertEqual(set(entry), {"vi-VN", "en-US"}, source)
            for text in entry.values():
                self.assertTrue(text.strip(), source)
                self.assertIsNone(re.search("[\u3000-\u9fff\uff00-\uffef]", text), text)
                self.assertEqual(sorted(PLACEHOLDER.findall(text)), sorted(PLACEHOLDER.findall(source)), source)


if __name__ == "__main__":
    unittest.main()
