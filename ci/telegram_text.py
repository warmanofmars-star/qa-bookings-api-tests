"""Текст уведомления в Telegram о прогоне GitHub Actions (job notify в api-tests.yml).

    python3 ci/telegram_text.py reports > telegram.txt

В папке — junit-stable.xml и junit-rc.xml из артефактов прогона, остальное — в окружении:
результаты job (API_RESULT, ALLURE_RESULT, PUBLISH_RESULT), коды ci/run.sh (STABLE_CODE,
RC_CODE), PAGE_URL, PR_NUMBER, PR_TITLE и стандартные переменные GITHUB_*.
Отправляет текст ci/notify_telegram.sh. Только стандартная библиотека, как в junit_summary.py.
"""

import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from junit_summary import collect

# Сборка, её отчёт и переменная с кодом ci/run.sh: 0 — прошли, 1 — есть упавшие,
# 2 — сбой инфраструктуры, пусто — до тестов не дошло.
BUILDS = [
    ("3.0.0 (gate)", "junit-stable.xml", "STABLE_CODE"),
    ("3.1.0-rc", "junit-rc.xml", "RC_CODE"),
]


def read_counts(report):
    """Счётчики из JUnit XML; None — отчёта нет, он повреждён или без тестов."""
    try:
        counts, _ = collect(ET.parse(report).getroot())
    except (OSError, ET.ParseError):
        return None
    return counts if counts["tests"] else None


def build_line(name, code, counts):
    if code not in ("0", "1"):
        # Отчёт не показываем, даже если он есть: он неполный или остался
        # в артефактах от прошлой попытки прогона.
        detail = f"код {code}" if code else "тесты не запускались или прерваны"
        return f"{name}: результатов нет, сбой инфраструктуры ({detail})"
    if counts is None:
        return f"{name}: результатов нет (отчёт JUnit не получен)"
    line = "{}: passed {passed}, xfailed {xfailed}, failed {failed}".format(name, **counts)
    return line + (f", skipped {counts['skipped']}" if counts["skipped"] else "")


def source_line(env):
    if env.get("GITHUB_EVENT_NAME") == "pull_request":
        title = " ".join(env.get("PR_TITLE", "").split())
        return f"PR #{env.get('PR_NUMBER', '')}: {title} (ветка {env.get('GITHUB_HEAD_REF', '')})"
    manual = env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    return f"Ветка: {env.get('GITHUB_REF_NAME', '')}" + (" (ручной запуск)" if manual else "")


def render(reports, env):
    api, allure, publish = (
        env.get(key, "") for key in ("API_RESULT", "ALLURE_RESULT", "PUBLISH_RESULT")
    )
    lines, failed, broken = [], [], []
    for name, report, key in BUILDS:
        code = env.get(key, "")
        if not code and api == "success":
            code = "0"  # job зелёная — тесты прошли, даже если её output не дошёл
        if code == "1":
            failed.append(name)
        elif code != "0":
            broken.append(name)
        lines.append(build_line(name, code, read_counts(reports / report)))

    problems = []
    if failed:
        problems.append(f"упавшие тесты: {', '.join(failed)}")
    if broken:
        problems.append(f"сбой инфраструктуры: {', '.join(broken)}")
    if api != "success" and not problems:
        problems.append("тесты прошли, но job тестов упала на другом шаге")
    if allure in ("failure", "cancelled"):
        problems.append("отчёт Allure не собран")
    if publish == "failure":
        problems.append("сбой публикации живого отчёта")

    head = (
        f"❌ QA Bookings API: {'; '.join(problems)}"
        if problems
        else "✅ QA Bookings API: новых падений нет"
    )
    run_url = "{GITHUB_SERVER_URL}/{GITHUB_REPOSITORY}/actions/runs/{GITHUB_RUN_ID}".format(**env)
    out = [head, source_line(env), "", *lines, "", f"Прогон: {run_url}"]
    if publish == "cancelled":
        # Например, в очереди публикаций её вытеснил более новый прогон.
        out.append("Живой отчёт не обновлён: публикация отменена")
    if env.get("PAGE_URL"):
        out.append(f"Живой отчёт: {env['PAGE_URL']}")
    return "\n".join(out)


if __name__ == "__main__":
    print(render(Path(sys.argv[1]), os.environ))
