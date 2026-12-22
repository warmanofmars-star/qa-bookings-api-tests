"""Сводка JUnit XML в Markdown для GITHUB_STEP_SUMMARY.

    python3 ci/junit_summary.py reports/junit-stable.xml --build "3.0.0 (gate)" --exit-code 0

Только стандартная библиотека: на раннере не ставим зависимости.
Нет отчёта или он битый — так и пишем, а не «0 упавших».
Код выхода 0, если сводка выведена: цвет job задаёт шаг с тестами.
"""

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# Смысл кодов ci/run.sh (для строки «Итог»).
EXIT_CODES = {
    "0": "все тесты прошли",
    # Код 0 при xfailed > 0: известные дефекты ожидаемо падают, «все прошли» — неправда.
    "0-xfailed": "новых падений нет (известные дефекты — xfailed)",
    "1": "есть упавшие тесты",
    "2": "сбой инфраструктуры (см. лог шага с тестами)",
}
MAX_LISTED = 50
MAX_MESSAGE = 150


def code_span(text):
    """Текст в `...`: обратные кавычки и переводы строк сломали бы Markdown."""
    return "`" + " ".join(text.replace("`", "'").split()) + "`"


def first_line(text, limit=MAX_MESSAGE):
    lines = (text or "").strip().splitlines()
    line = lines[0] if lines else ""
    return line if len(line) <= limit else line[: limit - 1] + "…"


def collect(root):
    """Счётчики и упавшие тесты по элементам testcase (атрибутам testsuite не верим)."""
    counts = {"tests": 0, "passed": 0, "failed": 0, "xfailed": 0, "skipped": 0}
    failed = []
    for case in root.iter("testcase"):
        counts["tests"] += 1
        name = "::".join(p for p in (case.get("classname", ""), case.get("name", "")) if p)
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        skipped = case.find("skipped")
        if problem is not None:
            counts["failed"] += 1
            kind = "error" if problem.tag == "error" else "failed"
            failed.append((name, kind, first_line(problem.get("message") or problem.text)))
        elif skipped is not None:
            # pytest пишет xfail как <skipped type="pytest.xfail">.
            key = "xfailed" if skipped.get("type") == "pytest.xfail" else "skipped"
            counts[key] += 1
        else:
            counts["passed"] += 1
    return counts, failed


def outcome_line(exit_code, counts=None):
    """Строка «Итог»; смысл кода 0 зависит от того, есть ли xfailed."""
    key = exit_code
    if exit_code == "0" and counts and counts["xfailed"] > 0:
        key = "0-xfailed"
    meaning = EXIT_CODES.get(key, "неожиданный код")
    return [f"Итог `ci/run.sh`: код {exit_code} — {meaning}.", ""]


def render(report, build, exit_code):
    out = [f"### API-тесты: {build}", ""]
    if exit_code is not None:
        # Счётчики ещё неизвестны; строку уточним после разбора отчёта.
        out += outcome_line(exit_code)

    if not report.is_file() or report.stat().st_size == 0:
        out.append(f"**Отчёта нет** (`{report.as_posix()}`): тесты не запускались или упали")
        out.append("до записи отчёта. Результат неизвестен — см. лог job.")
        return out
    try:
        root = ET.parse(report).getroot()
    except ET.ParseError as exc:
        out.append(f"**Отчёт повреждён** (`{report.as_posix()}`): XML не разобран ({exc}).")
        out.append("Результат неизвестен — см. лог job.")
        return out

    counts, failed = collect(root)
    if exit_code is not None:
        out[2:4] = outcome_line(exit_code, counts)
    if counts["tests"] == 0:
        out.append(f"**В отчёте нет тестов** (`{report.as_posix()}`). Результат неизвестен.")
        return out

    out += [
        "| всего | passed | failed | xfailed | skipped |",
        "|---:|---:|---:|---:|---:|",
        "| {tests} | {passed} | {failed} | {xfailed} | {skipped} |".format(**counts),
        "",
    ]
    if not failed:
        out.append("Упавших тестов нет.")
        return out
    out.append(f"**Упавшие тесты ({len(failed)}):**")
    out.append("")
    for name, kind, message in failed[:MAX_LISTED]:
        line = f"- {code_span(name)}"
        if kind == "error":
            line += " (error)"
        if message:
            line += f" — {code_span(message)}"
        out.append(line)
    if len(failed) > MAX_LISTED:
        out.append(f"- … и ещё {len(failed) - MAX_LISTED}: полный список в артефакте JUnit XML")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path, help="путь к JUnit XML")
    parser.add_argument("--build", required=True, help="сборка стенда, например «3.0.0 (gate)»")
    parser.add_argument("--exit-code", help="код ci/run.sh для строки «Итог»")
    args = parser.parse_args(argv)
    exit_code = args.exit_code or None
    print("\n".join(render(args.report, args.build, exit_code)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
