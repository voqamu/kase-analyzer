"""Запуск: python run.py  — загрузить данные KASE, посчитать прогноз и собрать report.html.

Параметры:
  --refresh   игнорировать кеш и скачать всё заново
  --open      открыть отчёт в браузере после сборки
"""
import argparse
import shutil
import webbrowser

import analyze
import bonds
import config
import diary
import fetch
import report


def main():
    p = argparse.ArgumentParser(description="Анализ акций KASE")
    p.add_argument("--refresh", action="store_true", help="скачать данные заново, не используя кеш")
    p.add_argument("--open", action="store_true", help="открыть отчёт в браузере")
    a = p.parse_args()

    if a.refresh and config.CACHE_DIR.exists():
        shutil.rmtree(config.CACHE_DIR)
    data = fetch.fetch_all()
    print("Считаю метрики и сценарии...")
    result = analyze.analyze(data)
    try:
        result["bonds"] = bonds.collect(result["rf_kzt"], result["rf_usd"])
    except Exception as e:  # облигации — дополнение: их сбой не должен ломать отчёт по акциям
        print(f"  ! облигации не загружены: {e}")
        result["bonds"] = {"rows": [], "curve": {}, "error": str(e)}
    try:
        result["diary"] = diary.update(result)
    except Exception as e:  # дневник — дополнение: его сбой не должен ломать отчёт
        print(f"  ! дневник прогнозов не обновлён: {e}")
        result["diary"] = {"error": str(e)}
    path = report.build(result)
    n = sum(1 for s in result["stocks"] if s.get("eligible"))
    print(f"Готово: {path}")
    print(f"Бумаг: {len(result['stocks'])}, с прогнозом: {n}, облигаций: {len(result['bonds']['rows'])}, TONIA: {result['rf_kzt']}%")
    if a.open:
        webbrowser.open(path)


if __name__ == "__main__":
    main()
